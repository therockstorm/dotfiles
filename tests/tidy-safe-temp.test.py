#!/usr/bin/env python3
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

RUN_COMMAND = subprocess.run

spec = importlib.util.spec_from_file_location('tidy_temp', Path(__file__).resolve().parents[1] / 'lib/tidy_safe_temp.py')
tidy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tidy)


class TempCleanupTest(unittest.TestCase):
    def setUp(self):
        self.fixture = tempfile.TemporaryDirectory(prefix='tidy-temp-test.')
        self.addCleanup(self.fixture.cleanup)
        self.root = Path(self.fixture.name).resolve()
        self.second = self.root / 'second-root'
        self.second.mkdir()
        self.now = time.time() + 8 * 86400
        self.clock = patch.object(tidy.time, 'time', return_value=self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.lsof = patch.object(tidy.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'p1\nn/unrelated\n', ''))
        self.probe = self.lsof.start()
        self.addCleanup(self.lsof.stop)

    def scratch(self, name, root=None):
        path = (root or self.root) / name
        path.mkdir()
        (path / tidy.MARKER).touch()
        (path / 'data').write_text('disposable')
        return path

    def run_cleanup(self, apply=False, **kwargs):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = tidy.cleanup([self.root, self.second, self.root], apply=apply, assume_yes=True, **kwargs)
        return code, output.getvalue()

    def test_dry_run_and_apply_both_roots(self):
        first = self.scratch('first')
        second = self.scratch('second', self.second)
        unmarked = self.root / 'unmarked'
        unmarked.mkdir()
        (unmarked / 'valuable').write_text('keep')
        code, output = self.run_cleanup()
        self.assertEqual(code, 0)
        self.assertIn('SAFE temp directories: 2', output)
        self.assertEqual(output.count(f'Temp root: {self.root}\n'), 1)
        self.assertTrue(first.exists())
        self.assertEqual(self.run_cleanup(apply=True)[0], 0)
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())
        self.assertTrue((unmarked / 'valuable').exists())

    def test_protected_contents(self):
        recent = self.scratch('recent')
        os.utime(recent / 'data', (self.now, self.now))
        git = self.scratch('git')
        (git / '.git').write_text('gitdir: /elsewhere')
        nested = self.scratch('nested')
        (nested / 'sub').mkdir()
        (nested / 'sub' / '.git').mkdir()
        bare = self.scratch('bare')
        (bare / 'HEAD').write_text('ref: refs/heads/main')
        special = self.scratch('special')
        os.mkfifo(special / 'pipe')
        self.assertEqual(self.run_cleanup(apply=True)[0], 0)
        for path in (recent, git, nested, bare, special):
            self.assertTrue(path.exists(), path)

    def test_ctime_protects_copied_old_data_and_new_markers(self):
        recent = self.scratch('new-marker')
        for path in recent.iterdir():
            os.utime(path, (1, 1))
        os.utime(recent, (1, 1))
        self.clock.stop()
        code, output = self.run_cleanup(apply=True)
        self.assertEqual(code, 0)
        self.assertTrue(recent.exists())
        self.assertIn('changes within the last seven days', output)

    def test_symlinks_do_not_escape_root(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'valuable').write_text('keep')
        scratch = self.scratch('links')
        (scratch / 'link').symlink_to(outside, target_is_directory=True)
        alias = self.root / 'alias'
        alias.symlink_to(scratch, target_is_directory=True)
        self.assertEqual(self.run_cleanup(apply=True)[0], 0)
        self.assertFalse(scratch.exists())
        self.assertTrue((outside / 'valuable').exists())
        self.assertTrue(alias.is_symlink())

    def test_invalid_marker_and_exclusions(self):
        invalid = self.scratch('invalid')
        (invalid / tidy.MARKER).write_text('not an empty marker')
        excluded = self.scratch('excluded')
        self.assertEqual(self.run_cleanup(apply=True, excludes=['excluded'])[0], 0)
        self.assertTrue(invalid.exists())
        self.assertTrue(excluded.exists())

    def test_nested_exclusions_preserve_the_parent(self):
        scratch = self.scratch('parent')
        child = scratch / 'precious'
        child.mkdir()
        for excludes in (['precious'], [str(child)]):
            self.assertEqual(self.run_cleanup(apply=True, excludes=excludes)[0], 0)
            self.assertTrue(scratch.exists())

    def test_unsafe_permissions_and_marker_links(self):
        writable = self.scratch('writable')
        (writable / 'data').chmod(0o666)
        marker_link = self.scratch('marker-link')
        marker = marker_link / tidy.MARKER
        marker.unlink()
        marker.symlink_to(writable / tidy.MARKER)
        self.assertEqual(self.run_cleanup(apply=True)[0], 0)
        self.assertTrue(writable.exists())
        self.assertTrue(marker_link.exists())

    def test_active_and_unavailable_process_probe(self):
        scratch = self.scratch('active')
        for probe in [subprocess.CompletedProcess([], 0, f'p1\nn{scratch}/data\n', ''),
                      subprocess.CompletedProcess([], 1, '', ''),
                      subprocess.CompletedProcess([], 0, 'p1\nn/unrelated\n', 'permission denied')]:
            self.probe.return_value = probe
            self.run_cleanup(apply=True)
            self.assertTrue(scratch.exists())

    def test_revalidate_process_and_contents_after_confirmation(self):
        for change in ('active', 'modified'):
            scratch = self.scratch(change)
            def confirm(_):
                if change == 'active':
                    self.probe.return_value = subprocess.CompletedProcess([], 0, f'p1\nn{scratch}\n', '')
                else:
                    (scratch / 'new-data').write_text('keep')
                return 'y'
            with patch('builtins.input', side_effect=confirm), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(tidy.cleanup([self.root], apply=True), 1)
            self.assertTrue(scratch.exists())
            self.probe.return_value = subprocess.CompletedProcess([], 0, 'p1\nn/unrelated\n', '')
            # Keep the prior case out of the next audit.
            (scratch / tidy.MARKER).unlink()

    def test_temp_failure_does_not_abort_git_audit(self):
        shim = self.root / 'bin'
        shim.mkdir()
        python = shim / 'python3'
        python.write_text('#!/bin/sh\nexit 23\n')
        python.chmod(0o755)
        binary = Path(__file__).resolve().parents[1] / 'bin/tidy-safe'
        env = dict(os.environ, PATH=str(shim) + os.pathsep + os.environ['PATH'])
        for flags, git_expected in ((['--temp'], True), (['--temp-only'], False)):
            result = RUN_COMMAND([str(binary), '--recursive', str(self.second), *flags], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 23, result.stderr)
            self.assertEqual('Repositories scanned: 0' in result.stdout, git_expected)

    def clone(self, name, browser='com.google.Chrome'):
        path = self.root / 'X' / f'{browser}.code_sign_clone' / f'code_sign_clone.{name}'
        bundle = path / 'Google Chrome.app.bundle' / 'Contents'
        bundle.mkdir(parents=True)
        (bundle / 'Info.plist').write_text('plist')
        return path

    def test_browser_clones(self):
        leaked = self.clone('leaked')
        other_browser = self.clone('edge', 'com.microsoft.edgemac')
        recent = self.clone('recent')
        os.utime(recent, (self.now, self.now))
        running = self.clone('running')
        self.probe.return_value = subprocess.CompletedProcess(
            [], 0, f'p1\nn{running}/Google Chrome.app.bundle/Contents/Info.plist\n', '')
        unrelated = self.root / 'X' / 'com.google.Chrome.code_sign_clone' / 'keep-me'
        unrelated.mkdir()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(tidy.cleanup([self.second], clone_roots=[self.root / 'X', self.root / 'missing']), 0)
        self.assertIn('SAFE browser clones: 2', output.getvalue())
        self.assertTrue(leaked.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tidy.cleanup([self.second], apply=True, assume_yes=True, clone_roots=[self.root / 'X']), 0)
        self.assertFalse(leaked.exists())
        self.assertFalse(other_browser.exists())
        for path in (recent, running, unrelated):
            self.assertTrue(path.exists(), path)

    def test_browser_clone_symlinks_are_kept(self):
        outside = self.root / 'outside' / 'code_sign_clone.outside'
        (outside / 'Google Chrome.app.bundle').mkdir(parents=True)
        parent = self.root / 'X' / 'com.google.Chrome.code_sign_clone'
        parent.mkdir(parents=True)
        (parent / 'code_sign_clone.link').symlink_to(outside, target_is_directory=True)
        (self.root / 'X' / 'linked.code_sign_clone').symlink_to(outside.parent, target_is_directory=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tidy.cleanup([self.second], apply=True, assume_yes=True, clone_roots=[self.root / 'X']), 0)
        self.assertTrue((outside / 'Google Chrome.app.bundle').exists())

    def test_browser_clone_revalidated_after_confirmation(self):
        clone = self.clone('reopened')
        def confirm(_):
            self.probe.return_value = subprocess.CompletedProcess([], 0, f'p1\nn{clone}\n', '')
            return 'y'
        with patch('builtins.input', side_effect=confirm), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tidy.cleanup([self.second], apply=True, clone_roots=[self.root / 'X']), 1)
        self.assertTrue(clone.exists())

    def test_browser_clone_exclusions(self):
        clone = self.clone('excluded')
        for excludes in (['com.google.Chrome.code_sign_clone'], [str(clone)]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(tidy.cleanup([self.second], apply=True, assume_yes=True, excludes=excludes, clone_roots=[self.root / 'X']), 0)
            self.assertTrue(clone.exists())

    def test_declining_confirmation_preserves_candidates(self):
        scratch = self.scratch('declined')
        with patch('builtins.input', return_value='n'), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(tidy.cleanup([self.root], apply=True), 0)
        self.assertTrue(scratch.exists())


if __name__ == '__main__':
    unittest.main()
