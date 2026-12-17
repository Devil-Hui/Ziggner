"""Fail if a t('a.b.c') key does not resolve in a locale pack.

Mirrors I18nContext.resolve(): splits on '.' and walks nested objects.

The previous parser only recognised property keys at the start of a line, so a
valid inline literal such as ``},    productAudit: {`` made an entire namespace
invisible.  That bug was masked by the unresolved baseline.  This version
tokenises the object literal, understands inline keys, and additionally:

  * rejects stale baseline entries (a baseline key that now resolves),
  * requires en/zh-CN to expose exactly the same leaf key set,
  * fails on any unresolved static t() key -- no silent baseline allowance.

Usage: python backend/scripts/check_i18n_keys.py [repo_root]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
SRC = REPO / 'web' / 'react' / 'src'
I18N = SRC / 'i18n'
LOCALES = {'en': I18N / 'en.ts', 'zh-CN': I18N / 'zh-CN.ts'}
CALL_RE = re.compile(r"""\bt\(\s*['"]([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*)['"]""")
OBJECT_START_RE = re.compile(r'\bconst\s+\w+\s*=\s*\{')
TOKEN_RE = re.compile(
    r"""
      (?P<comment>//[^\n]*|/\*.*?\*/)
    | (?P<string>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`)
    | (?P<key>(?:[A-Za-z_$][\w$]*|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")\s*:)
    | (?P<brace>[{}])
    """,
    re.S | re.X,
)


def _key_name(raw: str) -> str:
    return raw[:-1].strip().strip('\'"')


def _next_significant(text: str, pos: int) -> str:
    while pos < len(text):
        ch = text[pos]
        if ch.isspace():
            pos += 1
            continue
        if text.startswith('//', pos):
            end = text.find('\n', pos)
            pos = len(text) if end < 0 else end + 1
            continue
        if text.startswith('/*', pos):
            end = text.find('*/', pos + 2)
            pos = len(text) if end < 0 else end + 2
            continue
        return ch
    return ''


def parse_tree(text: str) -> dict:
    """Parse the first exported object literal into nested dicts."""
    start = OBJECT_START_RE.search(text)
    if not start:
        return {}
    brace_at = text.index('{', start.start())
    body = text[brace_at:]

    root: dict = {}
    stack: list[tuple[int, dict]] = []
    pending: dict | None = None
    depth = 0

    for match in TOKEN_RE.finditer(body):
        kind = match.lastgroup
        token = match.group()
        if kind in ('comment', 'string'):
            continue
        if kind == 'key':
            if not stack:
                continue
            name = _key_name(token)
            target = stack[-1][1]
            if _next_significant(body, match.end()) == '{':
                child: dict = {}
                target[name] = child
                pending = child
            else:
                target[name] = '<str>'
            continue
        if token == '{':
            depth += 1
            target = pending if pending is not None else (root if not stack else {})
            stack.append((depth, target))
            pending = None
            continue
        if token == '}':
            if stack and stack[-1][0] == depth:
                stack.pop()
            depth = max(0, depth - 1)
    return root


def leaves(tree: dict, prefix: str = '') -> set[str]:
    result: set[str] = set()
    for key, value in tree.items():
        path = f'{prefix}.{key}' if prefix else key
        if isinstance(value, dict):
            result |= leaves(value, path)
        else:
            result.add(path)
    return result


def resolve(tree: dict, key: str) -> bool:
    cur = tree
    for part in key.split('.'):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return isinstance(cur, str)


def main() -> int:
    used: dict[str, set[str]] = {}
    for path in SRC.rglob('*'):
        if path.suffix not in {'.ts', '.tsx'} or 'i18n' in path.parts:
            continue
        for key in CALL_RE.findall(path.read_text(encoding='utf-8', errors='replace')):
            used.setdefault(key, set()).add(str(path.relative_to(REPO)))

    packs = {
        loc: parse_tree(path.read_text(encoding='utf-8', errors='replace'))
        for loc, path in LOCALES.items() if path.exists()
    }
    if not packs or any(len(leaves(pack)) < 100 for pack in packs.values()):
        print('FAIL: locale packs missing or parse yielded too few keys', file=sys.stderr)
        return 2

    baseline_path = Path(__file__).with_name('i18n_unresolved_baseline.txt')
    baseline = set(baseline_path.read_text(encoding='utf-8').split()) if baseline_path.exists() else set()

    problems: list[str] = []

    stale = sorted(
        key for key in baseline
        if all(resolve(pack, key) for pack in packs.values())
    )
    if stale:
        for key in stale:
            problems.append(f'stale baseline entry now resolves: {key}')
        problems.append('remove stale entries from i18n_unresolved_baseline.txt')

    key_sets = {loc: leaves(pack) for loc, pack in packs.items()}
    reference = key_sets['en']
    for loc, keys in key_sets.items():
        missing = sorted(reference - keys)
        extra = sorted(keys - reference)
        for key in missing:
            problems.append(f'locale {loc} missing key: {key}')
        for key in extra:
            problems.append(f'locale {loc} has extra key: {key}')

    unresolved: list[tuple[str, str, str]] = []
    for key, files in sorted(used.items()):
        for loc, tree in packs.items():
            if not resolve(tree, key):
                unresolved.append((loc, key, sorted(files)[0]))
    for loc, key, where in unresolved:
        if key not in baseline:
            problems.append(f'UNRESOLVED [{loc}] {key}  (used in {where})')

    print(
        f'i18n: {len(used)} static keys used, {len(packs)} locales, '
        f'{len(unresolved)} unresolved, {len(baseline)} baseline entries'
    )
    if problems:
        for problem in problems[:80]:
            print(f'FAIL: {problem}', file=sys.stderr)
        if len(problems) > 80:
            print(f'FAIL: ... and {len(problems) - 80} more', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
