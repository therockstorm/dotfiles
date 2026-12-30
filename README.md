# dotfiles

Machine configuration converged by Homebrew and
[mise](https://mise.jdx.dev/): Homebrew owns system packages and applications;
mise owns runtimes, dotfile symlinks, macOS defaults, repositories, and tasks.

## Installation

```sh
curl -fsSL https://raw.githubusercontent.com/therockstorm/dotfiles/main/install.sh | bash
```

Idempotent — rerun at any point. On a brand-new Mac it triggers Apple's
Command Line Tools dialog (accept it) and waits for that install to finish
before continuing. The script installs Homebrew and mise, clones this repo to
`~/dev/dotfiles`, seeds the one symlink mise can't create for itself
(`~/.config/mise/config.toml`), and hands off to `mise bootstrap --yes`.

Re-run `mise bootstrap` any time to converge; its final task runs
`brew bundle --no-upgrade --file ~/dev/dotfiles/Brewfile`. `mise bootstrap status` shows
mise-managed drift. If a real file already exists at a symlink target, add
`--force-dotfiles`.

## How it's layered

- `Brewfile`: system formulae, casks, and third-party taps.
- `.config/mise/config.toml`: Node, dotfiles, macOS defaults, repositories,
  and bootstrap orchestration.
- Native installers: Claude Code and Codex, so their updates land promptly.

Manual steps not yet automated:

- Install the App Store app Amphetamine.
- Install [Rex](https://www.superlogical.com/rex) (no Homebrew cask). Bootstrap
  sets its font and theme; quit Rex before bootstrapping, or relaunch it after.
- Optionally run `bin/remove-preinstalled-apps` once to delete the iLife/iWork
  suite (prompts before deleting; SIP-protected apps can only be hidden).
- System Settings > Displays > select More Space.
- System Settings > Displays > Night Shift > Schedule.
- System Settings > Keyboard > Keyboard Shortcuts > Spotlight > off.
- System Settings > Keyboard > Keyboard Shortcuts > Screenshots > off.
- Slack > Settings > Notifications > Sound & appearance > Show a badge on
  Slack's icon to indicate new activity: off.

## Claude subscription pool

The personal bootstrap installs CLIProxyAPI and runs it on `127.0.0.1:8317`
at login. It generates its API key, configuration, and OAuth credential directory
under `~/.config/claude-proxy/`, outside this repository. Sign in once per account:

```sh
cliproxyapi -config ~/.config/claude-proxy/config.json -claude-login
```

Switch browser accounts between authorizations. `claude-pooled` sends model
requests through the pool while retaining the regular Claude Code login and
settings. In T3 Code, use `~/.local/bin/claude-pooled` as the Claude executable.
The regular `claude` command continues using its existing login directly.
Sessions stay on the same subscription for cache reuse; new sessions rotate.

For pooled limits in T3 Code, add a usage hub under Settings → Providers →
Usage providers, using `http://127.0.0.1:8317` and the private
`~/.config/claude-proxy/management-key`. Set the Claude provider's
`ANTHROPIC_BASE_URL` environment variable to that same URL so T3 associates
its thread limits with the pool. The management API accepts local connections
only; its key is separate from the model API key and grants administrative
access to the proxy. The bootstrap stores a stable bcrypt hash in the proxy
configuration so reapplying it leaves the running service unchanged.

When Dispatch is installed, the bootstrap also starts its model relay. Enable
“Route my Claude work through this machine” on the machine in Dispatch. The
relay offers no local working directories by default. Keep this Mac awake and
online while routed work runs; an unavailable relay can cause requests to fail.

Reapply services with `python3 ~/dev/dotfiles/bin/configure-claude-proxy`.
Service logs live under `~/.config/claude-proxy/`. To stop either service:

```sh
launchctl bootout gui/$(id -u)/local.claude-proxy
launchctl bootout gui/$(id -u)/local.dispatch-model-relay
```

## Git cleanup

`tidy-safe --recursive ~/dev` audits repositories without deleting anything.
Add `--apply --yes` to remove worktrees and branches with merge proof.

To also remove inactive worktrees while retaining their unmerged branches:

```sh
tidy-safe --recursive ~/dev --inactive-worktrees --apply --yes
```

This opt-in mode requires no Git activity in the preceding 24 hours and no
process with a working directory inside the worktree. It checks Git metadata
timestamps and uses `lsof`; if either check is unavailable, it keeps the worktree.
The activity checks apply to existing worktrees, including merged worktrees.
Missing directories retain the normal stale-registration cleanup policy.

Clean worktrees and partial removals with no unique surviving contents can be
removed when their exact commit remains on a local branch. Partial removals
with missing `.git` markers are repaired and rechecked before removal. Modified,
staged-only, or untracked data, locked worktrees, and Git operations remain
protected. A worktree that is otherwise clean, with only leftover `.watchman-cookie-*`
files untracked, is treated as clean, and
cleanup deletes the cookies just before the normal, unforced `git worktree remove`.
Detached unmerged worktrees still require merge proof.

A rebase, bisect, or cherry-pick protects its affected branch. Unrelated merged
branches can still be cleaned up; if the operation's branch cannot be identified,
branch cleanup stays blocked. Cleanup revalidates candidates before deletion.

To include temporary directories, add `--temp`; to skip Git cleanup entirely,
use `--temp-only` (works outside a repository):

```sh
tidy-safe --temp-only                 # dry run for /tmp and $TMPDIR
tidy-safe --temp-only --apply         # review candidates, then confirm
tidy-safe --recursive ~/dev --temp --apply --yes
```

Temp cleanup requires Python 3 and `lsof`. In the temp roots it only considers
direct child folders explicitly designated disposable with an empty
`.tidy-safe-disposable` file; leaked browser clones, described below, are the one
unmarked exception. Create that marker when creating scratch space:

```sh
scratch=$(mktemp -d "${TMPDIR:-/tmp}/agent-scratch.XXXXXX")
touch "$scratch/.tidy-safe-disposable"
```

Marking a folder authorizes deletion of its entire contents. Existing unmarked
folders, ordinary temp files, and other application temp data remain untouched. Both
roots are canonicalized and deduplicated; macOS `getconf DARWIN_USER_TEMP_DIR`
supplies the user root when `$TMPDIR` is unset. `--exclude` also protects temp folders
and folders containing an excluded path or name.

Every entry, including the marker and folder itself, must have modification and
change timestamps at least seven days old. A newly created marker therefore
starts a fresh seven-day waiting period, even on old scratch space. Any Git
metadata, special files, foreign ownership, group/world write permissions, or
mounted filesystem keeps the folder. Root symlinks are retained; symlinks inside
an eligible folder are removed without following their targets.

The process probe checks the current user's open files, mapped files, and working
directories. An unavailable or warning-producing probe blocks temp cleanup. Temp failures
produce a nonzero exit status but do not prevent the requested Git cleanup.
Before deletion, cleanup repeats the probe and compares a fresh filesystem
snapshot with the audited one. This is conservative best-effort cleanup, not a
transaction with running applications: a process can start after the final check.
Only mark scratch data that can be discarded; keep checkouts and useful results
outside these marked folders. Git worktree cleanup retains its existing policy.

On macOS, temp cleanup also removes browser code-sign clones from the `X`
folder beside the user temp root (`X/*.code_sign_clone/code_sign_clone.*`).
Chrome and other Chromium browsers copy their app bundle there on every launch,
about 1.5 GB each, and leak the copy when the process is killed instead of quit,
which browser automation does routinely. These clones need no marker: a clone is
removed when no process has a file open inside it and the clone folder has not
changed for a day. Symlinked clones or clone parents are retained, `--exclude`
protects clones as it does temp folders, and each clone is re-probed just
before deletion.

`mise bootstrap` installs the `tidy-safe` LaunchAgent
(`.config/launchd/tidy-safe.plist`), which runs
`tidy-safe --recursive ~/dev --inactive-worktrees --temp --apply --yes` daily at
04:00, or once after wake when the Mac slept through that time. Each run writes
`~/Library/Logs/tidy-safe.log`, starting with its UTC timestamp; the six runs
before it are kept as `tidy-safe.log.1` (newest) to `tidy-safe.log.6`. After
editing the plist, run `mise dot apply` to copy it (add `--force` if mise
reports a conflict with the installed copy), then reload the job outside
its 04:00 run, since unloading stops a cleanup in progress:

```sh
launchctl bootout gui/$(id -u)/tidy-safe
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/tidy-safe.plist
```

To pause it across logins until the next `mise bootstrap` re-enables it:

```sh
launchctl bootout gui/$(id -u)/tidy-safe
launchctl disable gui/$(id -u)/tidy-safe
```

To remove it for good, also delete its entry and bootstrap lines in
`.config/mise/config.toml` and `~/Library/LaunchAgents/tidy-safe.plist`.

Run the cleanup regression tests with:

```sh
(for test in tests/tidy-safe*.test.zsh; do zsh "$test" || exit; done)
python3 tests/tidy-safe-temp.test.py
```

## Agent notes

For an AI agent: run the Installation one-liner. A human must accept the
Command Line Tools dialog, enter an administrator password for Homebrew, and
complete any vendor installer or permission prompts (notably Backblaze and AWS
VPN Client). Add `--force-dotfiles` when targets exist as real files. Verify
with `mise bootstrap status` (no missing entries),
`brew bundle check --no-upgrade --file ~/dev/dotfiles/Brewfile` and
`zsh -ic 'starship --version'`.

## Migrating from an old machine

These files are deliberately untracked. Copy them once:

- `~/.zshrc.local`: work exports, aliases, and the `miseup_logins` function
  `miseup` runs first (update repo path)
- `~/.config/op/*.env`: work 1Password scopes
- `~/.config/clipboard/`: work shell config sourced by `.zshrc`
- `~/.agents/AGENTS.local.md`: private agent instructions; shared instructions
  are symlinked from `.agents/AGENTS.md` in this repo

## Restoring gog after a wipe

`gog` is installed by the Brewfile. Enabled Google Cloud APIs
remain in their project, but local credentials and tokens do not.
Restore each OAuth Desktop client JSON from a secure backup, or
create a new client in the existing project. Personal-mode client
secrets cannot be shown again. Never commit client JSON or refresh
tokens to this public repository.

Import each client JSON and authorize its account in the browser.
Use `default` for work and `personal` for personal. Replace the
placeholders below, and select the required services and scopes:

```sh
gog --client <client> auth credentials <path-to-client-json>
gog --client <client> auth add <email>
```

See the [gog Quickstart](https://gogcli.sh/quickstart.html) and
[OAuth Clients](https://gogcli.sh/auth-clients.html) guides.

