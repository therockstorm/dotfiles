#!/usr/bin/env python3
"""Conservative cleanup of explicitly disposable, inactive temp directories and leaked browser clones."""

import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time

MARKER = '.tidy-safe-disposable'
QUIET_SECONDS = 7 * 86400
# Chromium browsers copy their app bundle here on every launch and leak the copy
# when the process is killed rather than quit, about 1.5 GB each.
CLONE_GLOB = '*.code_sign_clone/code_sign_clone.*'
CLONE_QUIET_SECONDS = 86400


class Keep(Exception):
    pass


def process_paths():
    result = subprocess.run(
        ['lsof', '-nP', '-a', '-u', str(os.getuid()), '-Fn'],
        capture_output=True, text=True, timeout=60,
    )
    paths = [line[1:] for line in result.stdout.splitlines() if line.startswith('n/')]
    if result.returncode or result.stderr.strip() or not paths:
        raise Keep('process activity unavailable')
    return [os.path.realpath(path) for path in paths]


def inventory(directory, cutoff, excludes):
    """Never follow symlinks; retain the complete snapshot for revalidation."""
    snapshot = {}
    stack = [directory]
    device = directory.lstat().st_dev
    while stack:
        path = stack.pop()
        info = path.lstat()
        if any("/" not in exclusion and exclusion in path.parts for exclusion in excludes):
            raise Keep("excluded")
        if info.st_uid != os.getuid():
            raise Keep('contains entries owned by another user')
        if not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o022:
            raise Keep('contains group- or world-writable entries')
        if info.st_dev != device:
            raise Keep('contains a mounted filesystem')
        if max(info.st_mtime, info.st_ctime) > cutoff:
            raise Keep('changes within the last seven days')
        if path.name in {'.git', '.hg', '.svn', 'HEAD', 'gitdir', 'commondir'}:
            raise Keep('contains version-control metadata')
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)):
            raise Keep('contains a socket, device, or other special file')
        snapshot[str(path.relative_to(directory))] = (
            info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns, info.st_nlink,
        )
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as children:
                stack.extend(Path(child.path) for child in children)
    return snapshot


def check_excludes(directory, excludes):
    for exclusion in excludes:
        if '/' not in exclusion and exclusion in directory.parts:
            raise Keep('excluded')
        if '/' in exclusion:
            excluded = Path(exclusion).resolve()
            if directory == excluded or excluded in directory.parents or directory in excluded.parents:
                raise Keep('excluded')


def audit(directory, cutoff, paths, excludes):
    if directory.is_symlink() or not directory.is_dir():
        raise Keep('not a real directory')
    if directory.stat().st_dev != directory.parent.stat().st_dev:
        raise Keep('directory is a mounted filesystem')
    check_excludes(directory, excludes)
    marker = directory / MARKER
    try:
        info = marker.lstat()
    except FileNotFoundError:
        raise Keep('no disposable marker')
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size or info.st_nlink != 1:
        raise Keep('invalid disposable marker (expected an empty, owned file with one hard link)')
    canonical = str(directory)
    if any(path == canonical or path.startswith(canonical + '/') for path in paths):
        raise Keep('process has an open file or working directory inside')
    return inventory(directory, cutoff, excludes)


def clone_identity(clone, parent, paths, excludes):
    """Audit a leaked browser code-sign clone; it carries no disposable marker."""
    check_excludes(clone, excludes)
    info = clone.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise Keep('not a real directory')
    if info.st_uid != os.getuid():
        raise Keep('owned by another user')
    if info.st_dev != parent.lstat().st_dev:
        raise Keep('directory is a mounted filesystem')
    if max(info.st_mtime, info.st_ctime) > time.time() - CLONE_QUIET_SECONDS:
        raise Keep('changes within the last day')
    canonical = os.path.realpath(clone)
    if any(path == canonical or path.startswith(canonical + '/') for path in paths):
        raise Keep('a running browser uses it')
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)


def clone_candidates(clone_roots, paths, excludes):
    candidates = []
    for root in clone_roots:
        root = Path(root)
        if root.is_symlink() or not root.is_dir():
            continue
        print(f'\nBrowser clone root: {root}')
        for clone in sorted(root.glob(CLONE_GLOB)):
            parent = clone.parent
            if parent.is_symlink() or not parent.is_dir():
                print(f'KEEP clone {clone}: parent is not a real directory')
                continue
            try:
                candidates.append((clone, parent, clone_identity(clone, parent, paths, excludes)))
                print(f'SAFE clone {clone}: unused; one day without changes')
            except (Keep, OSError) as error:
                print(f'KEEP clone {clone}: {error}')
    print(f'SAFE browser clones: {len(candidates)}')
    return candidates


def cleanup(roots, apply=False, assume_yes=False, excludes=(), clone_roots=()):
    cutoff = time.time() - QUIET_SECONDS
    candidates = []
    seen = set()
    try:
        paths = process_paths()
    except (Keep, OSError, subprocess.SubprocessError) as error:
        print(f'KEEP temp cleanup: {error}')
        return 1
    for root in roots:
        root = Path(root).resolve(strict=True)
        if root in seen:
            continue
        seen.add(root)
        print(f'\nTemp root: {root}')
        unmarked = 0
        for directory in sorted(root.iterdir()):
            # Ordinary application temp entries are outside the cleanup contract.
            if not os.path.lexists(directory / MARKER):
                unmarked += 1
                continue
            try:
                snapshot = audit(directory, cutoff, paths, excludes)
                candidates.append((directory, snapshot))
                print(f'SAFE temp {directory}: marked disposable; seven days without changes')
            except (Keep, OSError) as error:
                print(f'KEEP temp {directory}: {error}')
        print(f'Unmarked temp entries retained: {unmarked}')
    print(f'SAFE temp directories: {len(candidates)}')
    clones = clone_candidates(clone_roots, paths, excludes)
    if not apply:
        print('Dry run: rerun with --apply to delete only the SAFE temp directories and browser clones.')
        return 0
    if not candidates and not clones:
        return 0
    if not shutil.rmtree.avoids_symlink_attacks:
        print('KEEP temp cleanup: this Python lacks symlink-resistant directory deletion')
        return 1
    if not assume_yes and input('Delete the SAFE temp directories and browser clones? [y/N] ').lower() != 'y':
        print('No temp changes made.')
        return 0
    failures = 0
    for clone, parent, identity in clones:
        try:
            if clone_identity(clone, parent, process_paths(), excludes) != identity:
                raise Keep('directory changed after audit')
            shutil.rmtree(clone)
            print(f'REMOVED clone {clone}')
        except (Keep, OSError, subprocess.SubprocessError) as error:
            failures += 1
            print(f'FAILED clone {clone}: {error}', file=sys.stderr)
    for directory, snapshot in candidates:
        try:
            paths = process_paths()
            if audit(directory, cutoff, paths, excludes) != snapshot:
                raise Keep('directory changed after audit')
            shutil.rmtree(directory)
            print(f'REMOVED temp {directory}')
        except (Keep, OSError, subprocess.SubprocessError) as error:
            failures += 1
            print(f'FAILED temp {directory}: {error}', file=sys.stderr)
    return int(bool(failures))


def darwin_user_temp():
    result = subprocess.run(
        ['getconf', 'DARWIN_USER_TEMP_DIR'], check=True,
        capture_output=True, text=True, timeout=10,
    )
    user_temp = result.stdout.strip()
    if not user_temp:
        raise Keep('cannot determine the macOS user temp directory')
    return user_temp


def temp_roots():
    roots = ['/private/tmp' if sys.platform == 'darwin' else '/tmp']
    user_temp = os.environ.get('TMPDIR')
    if not user_temp and sys.platform == 'darwin':
        user_temp = darwin_user_temp()
    if user_temp:
        roots.append(user_temp)
    return roots


def clone_roots():
    """macOS keeps code-sign clones in X, beside the per-user T temp directory."""
    if sys.platform != 'darwin':
        return []
    return [str(Path(darwin_user_temp()).resolve().parent / 'X')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--yes', action='store_true')
    parser.add_argument('--exclude', action='append', default=[])
    args = parser.parse_args()
    try:
        return cleanup(temp_roots(), args.apply, args.yes, args.exclude, clone_roots())
    except (Keep, OSError, subprocess.SubprocessError, EOFError, KeyboardInterrupt) as error:
        print(f'tidy-safe temp: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
