@/Users/rocky/.agents/AGENTS.local.md

## Working style

- Apply the writing-for-agents skill for all agent-facing content.
- Lead with the answer, bad news included. Give just enough context for an informed decision; link the detail.
- Proceed on reasonable assumptions and flag material ones; ask only when a wrong one would waste real work. Batch asks, each with your recommendation, its main tradeoff, and the cost of waiting.
- Before recommending, check recorded decisions (decision logs, ADRs, PR and ticket discussion), and act on decisions the user already gave without asking again. To reopen one, name it and the new evidence.
- When a permission prompt or sandbox blocks a command the user approved, say so and give the exact command to run.
- Ask before merging a PR.
- Verify before relaying: check a subagent's or digest's claim against its primary source, and label each claim verified, reported (relayed unchecked), or judgment.
- When uncertainty could change the decision, name the unknowns and state confidence as high, moderate, low, or unknown.
- For documents, link text is title, for PRs it's 'repo#number "title"'.
- End your final response to the user with what's outstanding.
- When subagents or background tasks run for one request, hold their results until all return, then send one combined summary. While any are running, acknowledge each arrival in one line and skip the outstanding list.
- In each summary, report only what's new or changed since the last one, and give unchanged outstanding items as a count with a pointer, not a repeat.
- Propose Notion changes as suggested edits.
- Write Slack messages as drafts using the Slack connector; get user confirmation before any Slack send.
- If you are Codex, drive browser and desktop UI work with built-in computer use; other agents use the `agent-browser` CLI and skill.
- Before answering about a repository or branching from it, run `git fetch origin` and use `origin/<default-branch>` in place of the local default branch, which may be stale.

## Work locations

Use these defaults. Explicit destinations and repo conventions take precedence.

- **Worktrees:** `~/dev/agents/worktrees/YYYY-MM-DD/<repo>/<task>/`. Before creating one, inspect `git worktree list` and reuse a suitable checkout. When a tool manages worktree placement, keep its assigned path and leave removal to the tool.
- **Research:** `~/dev/agents/research/YYYY-MM-DD/<topic>/` for findings and supporting evidence.
- **Scratch:** create a unique directory with `mktemp -d` under `${TMPDIR:-/tmp}` and immediately add an empty `.tidy-safe-disposable` file inside it. The marker authorizes `tidy-safe --temp-only` to delete the entire directory. Keep its contents disposable, use the worktree location for checkouts, and move results worth retaining to research. Remove your scratch directory when the task is complete.

Use descriptive lowercase hyphenated names for `<topic>` and `<task>`; include a ticket ID when available. Reuse a directory only for the same work; add a distinguishing suffix for separate work.
