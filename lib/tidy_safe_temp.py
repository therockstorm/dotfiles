#!/usr/bin/env python3
"""Conservative cleanup of explicitly disposable, inactive temp directories."""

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


def audit(directory, cutoff, paths, excludes):
    if directory.is_symlink() or not directory.is_dir():
        raise Keep('not a real directory')
    if directory.stat().st_dev != directory.parent.stat().st_dev:
        raise Keep('directory is a mounted filesystem')
    for exclusion in excludes:
        if '/' not in exclusion and exclusion in directory.parts:
            raise Keep('excluded')
        if '/' in exclusion:
            excluded = Path(exclusion).resolve()
            if directory == excluded or excluded in directory.parents or directory in excluded.parents:
                raise Keep('excluded')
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


def cleanup(roots, apply=False, assume_yes=False, excludes=()):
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
    if not apply:
        print('Dry run: rerun with --apply to delete only the SAFE temp directories.')
        return 0
    if not candidates:
        return 0
    if not shutil.rmtree.avoids_symlink_attacks:
        print('KEEP temp cleanup: this Python lacks symlink-resistant directory deletion')
        return 1
    if not assume_yes and input('Delete the SAFE temp directories? [y/N] ').lower() != 'y':
        print('No temp changes made.')
        return 0
    failures = 0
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


def temp_roots():
    roots = ['/private/tmp' if sys.platform == 'darwin' else '/tmp']
    user_temp = os.environ.get('TMPDIR')
    if not user_temp and sys.platform == 'darwin':
        result = subprocess.run(
            ['getconf', 'DARWIN_USER_TEMP_DIR'], check=True,
            capture_output=True, text=True, timeout=10,
        )
        user_temp = result.stdout.strip()
        if not user_temp:
            raise Keep('cannot determine the macOS user temp directory')
    if user_temp:
        roots.append(user_temp)
    return roots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--yes', action='store_true')
    parser.add_argument('--exclude', action='append', default=[])
    args = parser.parse_args()
    try:
        return cleanup(temp_roots(), args.apply, args.yes, args.exclude)
    except (Keep, OSError, subprocess.SubprocessError, EOFError, KeyboardInterrupt) as error:
        print(f'tidy-safe temp: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
