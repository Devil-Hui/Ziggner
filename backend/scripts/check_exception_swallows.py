"""Track silent exception handlers and broad BLE001 suppressions.

Existing debt is explicit in a baseline. New `except ...: pass` or
`# noqa: BLE001` entries fail CI. Fix each with a narrow exception type and
structured logging before removing its baseline line.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
BACKEND = REPO / 'backend'
BASELINE = Path(__file__).with_name('exception_swallows_baseline.txt')


def collect() -> set[str]:
    items: set[str] = set()
    for path in BACKEND.rglob('*.py'):
        if 'logs' in path.parts or '__pycache__' in path.parts:
            continue
        source = path.read_text(encoding='utf-8', errors='replace')
        rel = path.relative_to(REPO).as_posix()
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                items.add(f'{rel}:{node.lineno}:silent-pass')
        for lineno, line in enumerate(source.splitlines(), start=1):
            if 'noqa: BLE001' in line:
                items.add(f'{rel}:{lineno}:BLE001')
    return items


def main() -> int:
    baseline = set(BASELINE.read_text(encoding='utf-8').splitlines()) if BASELINE.exists() else set()
    current = collect()
    new = sorted(current - baseline)
    stale = sorted(baseline - current)
    print(f'exception-swallow: {len(current)} current, {len(baseline)} baseline, '
          f'{len(new)} new, {len(stale)} stale')
    for item in new:
        print(f'FAIL: new swallowed exception: {item}', file=sys.stderr)
    for item in stale:
        print(f'FAIL: stale baseline entry (remove it): {item}', file=sys.stderr)
    return 1 if new or stale else 0


if __name__ == '__main__':
    raise SystemExit(main())
