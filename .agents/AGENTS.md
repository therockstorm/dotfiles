## Working style

- Apply the writing-for-agents skill for all agent-facing content.
- When uncertainty could change the decision, name the unknowns and state confidence as high, moderate, low, or unknown.
- Refer to PRs and documents by full title and link.
- End your final response to the user with what's outstanding.
- Propose Notion changes as suggested edits.
- Write Slack messages as drafts using the Slack connector; get user confirmation before any Slack send.
- If you are Codex, drive browser and desktop UI work with built-in computer use; other agents use the `agent-browser` CLI and skill.
- Before answering about a repository or branching from it, run `git fetch origin` and use `origin/<default-branch>` in place of the local default branch, which may be stale.
- For machine-specific instructions, read `~/.agents/AGENTS.local.md` if it exists.

## Work locations

Use these defaults. Explicit destinations and repo conventions take precedence.

- **Worktrees:** `~/dev/agents/worktrees/YYYY-MM-DD/<repo>/<task>/`. Before creating one, inspect `git worktree list` and reuse a suitable checkout. When a tool manages worktree placement, keep its assigned path and leave removal to the tool.
- **Research:** `~/dev/agents/research/YYYY-MM-DD/<topic>/` for findings and supporting evidence.
- **Scratch:** create a unique directory with `mktemp -d` under `${TMPDIR:-/tmp}` for disposable intermediate files. Move results worth retaining to research.

Use descriptive lowercase hyphenated names for `<topic>` and `<task>`; include a ticket ID when available. Reuse a directory only for the same work; add a distinguishing suffix for separate work.
