"""Detect git path case collisions that break case-insensitive checkouts.

GitHub tracks case-sensitive paths. Windows/macOS checkouts are often
case-insensitive, so an agent can edit `src/pages/admin/X.tsx` while git tracks
`src/pages/Admin/X.tsx`; the change silently disappears on CI. Fail when two
tracked paths collide after casefold, or when a disk path differs from its
tracked spelling only by case.
"""
from __future__ import annotations

import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
SKIP_DIRS = {'.git', 'node_modules', 'dist', '.pytest_cache', '__pycache__', '.cache'}


def tracked_paths() -> list[str]:
    out = subprocess.check_output(['git', '-C', str(REPO), 'ls-files', '-z'])
    return [p.decode('utf-8', 'replace') for p in out.split(b'\0') if p]


def disk_paths() -> list[str]:
    result: list[str] = []
    for path in REPO.rglob('*'):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(REPO).parts):
            continue
        result.append(path.relative_to(REPO).as_posix())
    return result


def main() -> int:
    tracked = tracked_paths()
    lower_to_tracked: dict[str, list[str]] = defaultdict(list)
    for path in tracked:
        lower_to_tracked[path.casefold()].append(path)

    problems: list[str] = []
    for lowered, paths in sorted(lower_to_tracked.items()):
        if len(paths) > 1:
            problems.append(f'tracked case collision: {paths}')

    tracked_set = set(tracked)
    for path in sorted(disk_paths()):
        candidates = lower_to_tracked.get(path.casefold(), [])
        if candidates and path not in tracked_set:
            problems.append(f'disk path case mismatch: {path} (tracked as {candidates[0]})')

    print(f'path-case: {len(tracked)} tracked files, {len(problems)} collisions')
    for problem in problems[:80]:
        print(f'FAIL: {problem}', file=sys.stderr)
    if len(problems) > 80:
        print(f'FAIL: ... and {len(problems) - 80} more', file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
