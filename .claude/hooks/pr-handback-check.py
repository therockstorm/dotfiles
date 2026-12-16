#!/usr/bin/env python3
"""Stop hook: block a handback once while a PR this session owns needs follow-through. Fails open."""
import json, os, re, subprocess, sys

PR_URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")
CAP = 20  # one GraphQL call covers them all; long CoS sessions own 10 to 16 PRs
FIELDS = """state isDraft reviewDecision mergeStateStatus author { login }
commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
reviewThreads(first: 100) { nodes { isResolved comments(last: 1) { nodes { author { login } } } } }"""


def session_prs(lines):
    """Return {pr_key: watching} for PRs the transcript created, linked or watched, oldest first."""
    prs, pending = {}, {}
    for line in lines:
        msg = json.loads(line).get("message") or {}
        for c in msg.get("content") if isinstance(msg.get("content"), list) else []:
            if c.get("type") == "tool_use":
                name, text = c.get("name", ""), json.dumps(c.get("input"))
                kind = name.rsplit("__", 1)[-1]
                if kind in ("link_pull_request", "link_pull_requests", "watch_pull_request", "unwatch_pull_request"):
                    for m in PR_URL.finditer(text):
                        key = "/".join(m.groups()).lower()
                        was = prs.pop(key, False)  # re-insert so the most recent mention sorts last
                        prs[key] = {"watch_pull_request": True, "unwatch_pull_request": False}.get(kind, was)
                if kind == "pull_request_create" or "gh pr create" in text:
                    pending[c.get("id")] = True
            elif c.get("type") == "tool_result" and pending.pop(c.get("tool_use_id"), None):
                for m in PR_URL.finditer(json.dumps(c.get("content"))):
                    prs.setdefault("/".join(m.groups()).lower(), False)
    return prs


def fetch(keys):
    parts = [f'p{i}: repository(owner: "{o}", name: "{r}") {{ pullRequest(number: {n}) {{ {FIELDS} }} }}'
             for i, (o, r, n) in enumerate(k.split("/") for k in keys)]
    out = subprocess.run(["gh", "api", "graphql", "-f", "query={ viewer { login } " + " ".join(parts) + " }"],
                         capture_output=True, text=True, timeout=10).stdout  # gh exits 1 on a partial error
    data = json.loads(out)["data"]
    return data["viewer"]["login"], {k: (data[f"p{i}"] or {}).get("pullRequest") for i, k in enumerate(keys)}


def problems(pr, viewer, delegate):
    if not pr or pr["state"] != "OPEN" or pr["isDraft"] or (pr.get("author") or {}).get("login") != viewer:
        return []
    unanswered = sum(1 for t in pr["reviewThreads"]["nodes"] if not t["isResolved"]
                     and [c["author"]["login"] for c in t["comments"]["nodes"] if c.get("author")] != [viewer])
    out = [f"{unanswered} review thread(s) with no reply"] if unanswered else []
    nodes = pr["commits"]["nodes"]
    unstable = pr["mergeStateStatus"] == "UNSTABLE"  # only optional checks are failing or pending
    rollup = None if unstable or not nodes else (nodes[0]["commit"].get("statusCheckRollup") or {}).get("state")
    if rollup in ("FAILURE", "ERROR"):
        out.append("checks failing")
    elif rollup in ("PENDING", "EXPECTED") and not delegate:
        out.append("checks pending")
    elif not delegate and not out and pr["reviewDecision"] == "APPROVED" and pr["mergeStateStatus"] in ("CLEAN", "UNKNOWN"):
        out.append("approved, green and mergeable but not merged")
    return out


def decide(hook_input, lines, fetcher=fetch, delegate=False):
    keys = [k for k, watching in session_prs(lines).items() if not watching][-CAP:]
    if hook_input.get("stop_hook_active") or not keys:
        return None
    viewer, states = fetcher(keys)
    found = [f"{k}: {', '.join(p)}" for k in keys if (p := problems(states.get(k), viewer, delegate))]
    return found and {"decision": "block", "reason": "PR follow-through check (read fresh from GitHub): " + "; ".join(found)
            + ". Fix it, watch the PR, or merge it under the merge rule. If the next step is genuinely the"
            " user's, say so in your reply and stop again; this check blocks only once."}


def main():
    try:
        hook_input = json.load(sys.stdin)
        with open(os.path.expanduser(hook_input["transcript_path"])) as f:
            result = decide(hook_input, f, delegate="delegated-task" in os.environ.get("T3CODE_THREAD_ID", ""))
        if result:
            print(json.dumps(result))
    except Exception:
        pass  # Fail open: gh missing, unauthenticated, rate-limited, timed out or malformed input.


if __name__ == "__main__":
    main()
