"""Fail if a t('a.b.c') key's leaf is absent from a locale pack.

Prevents the 9 historical fix commits for missing/wrong i18n keys (0fc3437,
e34042f, ...). Deliberately simple and false-positive-free: a key is considered
present when its leaf identifier appears as an object key in the locale file.
Catches the real failure mode (key never added to a pack) without a full TS AST.

Usage: python backend/scripts/check_i18n_keys.py [repo_root]
Exit 0 = no missing leaves; exit 1 = missing keys listed.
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
LEAF_RE = re.compile(r"(?:^|[{,\s])([A-Za-z_$][\w$]*)\s*:")


def leaf_keys(text: str) -> set[str]:
    return set(LEAF_RE.findall(text))


def main() -> int:
    used: dict[str, set[str]] = {}
    for p in SRC.rglob('*'):
        if p.suffix not in {'.ts', '.tsx'} or 'i18n' in p.parts:
            continue
        for key in CALL_RE.findall(p.read_text(encoding='utf-8', errors='replace')):
            used.setdefault(key, set()).add(str(p.relative_to(REPO)))

    packs = {loc: leaf_keys(p.read_text(encoding='utf-8', errors='replace'))
             for loc, p in LOCALES.items() if p.exists()}
    if not packs or any(len(k) < 100 for k in packs.values()):
        print('FAIL: locale packs missing or parse yielded too few keys', file=sys.stderr)
        return 2

    bad = []
    for key, files in sorted(used.items()):
        leaf = key.rsplit('.', 1)[-1]
        for loc, leaves in packs.items():
            if leaf not in leaves:
                bad.append((loc, key, sorted(files)[0]))
    for loc, key, where in bad:
        print(f'MISSING [{loc}] {key}  (used in {where})')
    print(f'i18n: {len(used)} keys used, {len(packs)} locales, {len(bad)} missing leaves')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
