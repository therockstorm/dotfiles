#!/usr/bin/env zsh
set -euo pipefail

aliases_file=${0:A:h:h}/source/aliases.zsh
test_root=$(mktemp -d "${TMPDIR:-/tmp}/miseup-test.XXXXXX")
test_root=${test_root:A}
trap 'rm -rf -- "$test_root"' EXIT

fail() {
  print -u2 -- "FAIL: $1"
  exit 1
}

mkdir -p "$test_root/bin" "$test_root/home" "$test_root/new"
export CALLS="$test_root/calls" RUNNING="" PROXY_PID=42 FAIL_CMD=""

# Every command miseup runs that changes anything is a stub that logs its call.
for name in brew git gh mise skills claude codex launchctl lsof; do
  cat > "$test_root/bin/$name" <<'STUB'
#!/bin/sh
call="${0##*/} $*"
echo "$call" >> "$CALLS"
case "$call" in
  "launchctl print "*) [ -z "$PROXY_PID" ] || echo "	pid = $PROXY_PID" ;;
  "lsof "*) printf 'p42\nftxt\nn%s\nftxt\nn/usr/lib/dyld\n' "$RUNNING" ;;
esac
[ -z "$FAIL_CMD" ] || case "$call" in "$FAIL_CMD"*) exit 1 ;; esac
STUB
  chmod +x "$test_root/bin/$name"
done
print '#!/bin/sh' > "$test_root/new/cliproxyapi"
chmod +x "$test_root/new/cliproxyapi"
ln -s ../new/cliproxyapi "$test_root/bin/cliproxyapi"

run_miseup() {
  : > "$CALLS"
  HOME="$test_root/home" PATH="$test_root/bin:/usr/bin:/bin" \
    zsh -fc 'source "$1"; eval "$2"; miseup' miseup-test "$aliases_file" "${1:-}" 2>&1
}

RUNNING="$test_root/old/cliproxyapi" run_miseup >/dev/null || fail "miseup with an old proxy"
grep -q '^launchctl kickstart -k gui/.*/local.claude-proxy$' "$CALLS" || fail "old proxy not restarted"

RUNNING="$test_root/new/cliproxyapi" run_miseup >/dev/null || fail "miseup with a current proxy"
! grep -q kickstart "$CALLS" || fail "current proxy restarted"

PROXY_PID="" run_miseup >/dev/null || fail "miseup without a running proxy"
! grep -q kickstart "$CALLS" || fail "unloaded proxy restarted"

run_miseup 'miseup_logins() { echo login >> "$CALLS"; }' >/dev/null || fail "miseup with logins"
[[ "$(head -n 1 "$CALLS")" == login ]] || fail "logins did not run first"

if output=$(run_miseup 'miseup_logins() { return 1; }'); then fail "login failure hidden"; fi
[[ "$output" == *"- miseup_logins"* ]] || fail "login failure not named"
grep -q '^brew upgrade' "$CALLS" || fail "login failure stopped the updates"

if output=$(FAIL_CMD="skills update" run_miseup); then fail "skills failure hidden"; fi
[[ "$output" == *"- skills update"* ]] || fail "skills failure not named"

if output=$(FAIL_CMD="git -C $test_root/home/dev/dotfiles pull --ff-only --no-rebase" run_miseup); then fail "pull failure hidden"; fi
[[ "$output" == *"- dotfiles pull"* ]] || fail "pull failure not named"
grep -q '^brew upgrade' "$CALLS" || fail "pull failure stopped the updates"

if output=$(FAIL_CMD="gh extension upgrade --all" run_miseup); then fail "gh failure hidden"; fi
[[ "$output" == *"- gh extension upgrade"* ]] || fail "gh failure not named"

if output=$(FAIL_CMD="codex plugin marketplace upgrade" run_miseup); then fail "codex plugin failure hidden"; fi
[[ "$output" == *"- codex plugin marketplace upgrade"* ]] || fail "codex plugin failure not named"
[[ "$output" == *"Free disk space: "[0-9]*" of "[0-9]* ]] || fail "free space not shown"

print "miseup tests passed"
