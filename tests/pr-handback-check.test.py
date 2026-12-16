#!/usr/bin/env python3
"""Replay recorded handbacks (2026-12-11 to 12-16): each fixture's PR tool calls and each PR's state then."""
import importlib.util, json, subprocess, sys, unittest; sys.dont_write_bytecode = True
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hook", ROOT / ".claude/hooks/pr-handback-check.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)
FIXTURES = [json.loads(l) for l in open(ROOT / "tests/fixtures/pr-handback-check.jsonl")]


def replay(fx, active=False):
    fetch = lambda keys: ("therockstorm", {k: fx["prs"].get(k, {"state": "MERGED"}) for k in keys})
    return hook.decide({"stop_hook_active": active}, fx["transcript"], fetcher=fetch)


class ReplayTest(unittest.TestCase):
    def test_fixtures(self):
        for fx in FIXTURES:
            with self.subTest(fx["id"]):
                result = replay(fx)
                print(fx["id"], "->", result and result["reason"].split(": ", 1)[1].split(". Fix")[0], file=sys.stderr)
                if fx["expect"] == "pass":
                    self.assertFalse(result)
                    continue
                for miss in fx["misses"]:
                    self.assertIn(miss, result["reason"])
                self.assertFalse(replay(fx, active=True), "second stop must pass")

    def test_fails_open(self):
        proc = subprocess.run([sys.executable, "-I", ROOT / ".claude/hooks/pr-handback-check.py"],
                              input='{"transcript_path": "/nonexistent"}', capture_output=True, text=True)
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_delegate_skips_pending(self):
        fx = next(f for f in FIXTURES if f["id"] == "miss-1-ci-pending")
        self.assertFalse(hook.decide({}, fx["transcript"], fetcher=lambda k: ("therockstorm", fx["prs"]), delegate=True))


if __name__ == "__main__":
    unittest.main()
