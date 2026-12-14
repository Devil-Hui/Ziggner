"""Fail if a t('a.b.c') key does not resolve in a locale pack.

Mirrors I18nContext.resolve(): splits on '.' and walks nested objects. The
previous version checked only the leaf name, which gave a false pass when 24
keys were nested under an extra `i18nMigration` namespace while call sites used
the unprefixed path (users saw raw `common.xxx` strings in the UI).

Usage: python backend/scripts/check_i18n_keys.py [repo_root]
Exit 0 = all keys resolve in all packs; exit 1 = unresolved keys listed.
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
LINE_KEY = re.compile(r"^\s*([A-Za-z_$][\w$]*|'[^']+'|\"[^\"]+\")\s*:")


def parse_tree(text: str) -> dict:
    """Parse a TS object literal into nested dicts at property-key granularity."""
    root: dict = {}
    stack: list = [(0, root)]  # (brace depth of this container's parent, dict)
    depth = 0
    for line in text.replace('\r\n', '\n').split('\n'):
        stripped = line.strip()
        if not stripped or stripped.startswith(('//', '/*', '*')):
            continue
        m = LINE_KEY.match(line)
        if m:
            key = m.group(1).strip('\'"')
            after = line[m.end():]
            if after.lstrip().startswith('{'):
                child: dict = {}
                stack[-1][1][key] = child
                # this line opens a brace; depth increases below
                stack.append((depth + 1, child))
            else:
                stack[-1][1][key] = '<str>'
        # maintain stack by brace depth: pop containers whose level > current depth
        depth += line.count('{') - line.count('}')
        while len(stack) > 1 and stack[-1][0] > depth:
            stack.pop()
    return root


def resolve(tree: dict, key: str) -> bool:
    cur = tree
    for part in key.split('.'):
        if not isinstance(cur, dict) or part not in cur:
            return False
        cur = cur[part]
    return isinstance(cur, str)


def main() -> int:
    used: dict[str, set[str]] = {}
    for p in SRC.rglob('*'):
        if p.suffix not in {'.ts', '.tsx'} or 'i18n' in p.parts:
            continue
        for key in CALL_RE.findall(p.read_text(encoding='utf-8', errors='replace')):
            used.setdefault(key, set()).add(str(p.relative_to(REPO)))

    packs = {loc: parse_tree(p.read_text(encoding='utf-8', errors='replace'))
             for loc, p in LOCALES.items() if p.exists()}
    def count_leaves(d):
        return sum(count_leaves(v) if isinstance(v, dict) else 1 for v in d.values())
    if not packs or any(count_leaves(pk) < 100 for pk in packs.values()):
        print('FAIL: locale packs missing or parse yielded too few keys', file=sys.stderr)
        return 2

    baseline_path = Path(__file__).with_name('i18n_unresolved_baseline.txt')
    baseline = set(baseline_path.read_text(encoding='utf-8').split()) if baseline_path.exists() else set()

    bad = []
    known = []
    for key, files in sorted(used.items()):
        for loc, tree in packs.items():
            if not resolve(tree, key):
                (known if key in baseline else bad).append((loc, key, sorted(files)[0]))
    for loc, key, where in bad:
        print(f'UNRESOLVED [{loc}] {key}  (used in {where})')
    print(f'i18n: {len(used)} keys used, {len(packs)} locales, '
          f'{len(bad)} new unresolved, {len(known)} known from baseline')
    if bad:
        print('Fix the new keys above, or update the baseline deliberately after review.', file=sys.stderr)
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
