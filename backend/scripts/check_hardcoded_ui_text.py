"""Fail on new hardcoded user-visible English text in JSX.

The repo already has a finite set of legacy hardcoded labels. This guard keeps
that set explicit in a baseline, rejects stale entries, and fails on any new
hardcoded English text in JSXText or user-visible JSX attributes. Currency
symbols are handled by ESLint and formatMoney.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
SRC = REPO / 'web' / 'react' / 'src'
BASELINE = Path(__file__).with_name('hardcoded_ui_text_baseline.txt')

TEXT_RE = re.compile(r'>([^<>{}]{2,120})<')
ATTR_RE = re.compile(
    r'\b(?:aria-label|title|placeholder|alt)="([^"{}]{2,120})"'
)
ENGLISH_RE = re.compile(r'[A-Za-z]{3,}')
TECHNICAL_RE = re.compile(r'^(?:[A-Z0-9._/-]+|e\.g\..*|ZG-[^ ]*)$')
# 只接受像自然语言的片段；代码符号会把 `=>`、`??`、数组、赋值等误当成文案。
TEXTUAL_RE = re.compile(r"^[A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff \u3001\uff0c.,'’!?:\-–—/()%&+]*$")


def valid(value: str) -> bool:
    stripped = value.strip()
    if not stripped or not ENGLISH_RE.search(stripped):
        return False
    if not TEXTUAL_RE.match(stripped):
        return False
    if TECHNICAL_RE.match(stripped):
        return False
    if stripped.startswith(('http://', 'https://', '/static/', '/media/')):
        return False
    return True


def collect() -> set[str]:
    violations: set[str] = set()
    for path in SRC.rglob('*.tsx'):
        if 'i18n' in path.parts or '__tests__' in path.parts or path.name.endswith('.test.tsx'):
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        rel = path.relative_to(REPO).as_posix()
        for regex in (TEXT_RE, ATTR_RE):
            for match in regex.finditer(text):
                value = ' '.join(match.group(1).split())
                if valid(value):
                    violations.add(f'{rel}|{value}')
    return violations


def main() -> int:
    baseline = set(BASELINE.read_text(encoding='utf-8').splitlines()) if BASELINE.exists() else set()
    current = collect()
    new = sorted(current - baseline)
    stale = sorted(baseline - current)

    print(f'hardcoded-ui-text: {len(current)} current, {len(baseline)} baseline, '
          f'{len(new)} new, {len(stale)} stale')
    for item in new[:80]:
        print(f'FAIL: new hardcoded UI text: {item}', file=sys.stderr)
    for item in stale[:80]:
        print(f'FAIL: stale baseline entry (remove it): {item}', file=sys.stderr)
    if len(new) + len(stale) > 80:
        print('FAIL: ... more violations truncated', file=sys.stderr)
    return 1 if new or stale else 0


if __name__ == '__main__':
    raise SystemExit(main())
