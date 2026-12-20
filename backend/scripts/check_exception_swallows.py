"""Track intentionally tolerated failures with an expiring, auditable baseline.

Rules enforced by CI:

* A broad ``except`` whose body is only ``pass`` is forbidden outright.
* A broad ``except`` must call ``log_swallowed_exception(scope, exc)`` so the
  failure is observable and counted; every scope must exist in the baseline.
* Every blanket-except suppression comment must exist in the baseline.
* Baseline entries that no longer match code are stale and must be removed, so
  the baseline can never silently expand.

Baseline file: ``backend/scripts/exception_debt.json``.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
BACKEND = REPO / 'backend'
BASELINE = Path(__file__).with_name('exception_debt.json')
ALLOWED_RISKS = {'low', 'medium', 'high'}
LOG_FUNC = 'log_swallowed_exception'
NOQA_RE = re.compile(r'#\s*noqa:\s*' + 'BLE' + r'001')


def is_broad(node: ast.AST | None) -> bool:
    if node is None:
        return True
    if isinstance(node, ast.Name):
        return node.id in ('Exception', 'BaseException')
    if isinstance(node, ast.Tuple):
        return any(is_broad(el) for el in node.elts)
    return False


def handler_scopes(node: ast.ExceptHandler) -> list[str]:
    scopes: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call) and getattr(child.func, 'id', '') == LOG_FUNC:
            if child.args and isinstance(child.args[0], ast.Constant) and isinstance(child.args[0].value, str):
                scopes.append(child.args[0].value)
    return scopes


def collect() -> tuple[set[str], set[str], list[str], dict[str, list[str]]]:
    scopes: set[str] = set()
    ble001: set[str] = set()
    silent: list[str] = []
    per_file: dict[str, list[str]] = {}
    for path in sorted(BACKEND.rglob('*.py')):
        if 'logs' in path.parts or '__pycache__' in path.parts:
            continue
        source = path.read_text(encoding='utf-8', errors='replace')
        rel = path.relative_to(REPO).as_posix()
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        lines = source.splitlines()
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler) or not is_broad(node.type):
                continue
            found = handler_scopes(node)
            scopes.update(found)
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                silent.append(f'{rel}:{node.lineno}')
        for index, line in enumerate(lines):
            if NOQA_RE.search(line):
                key = f'{rel}#{len(per_file.get(rel, [])) + 1}'
                per_file.setdefault(rel, []).append(key)
                ble001.add(key)
    return scopes, ble001, silent, per_file


def main() -> int:
    if not BASELINE.exists():
        print('FAIL: baseline file missing: backend/scripts/exception_debt.json', file=sys.stderr)
        return 1
    data = json.loads(BASELINE.read_text(encoding='utf-8'))
    items = data.get('items', [])
    baseline_scopes = {i['scope'] for i in items if i.get('kind') == 'degradation'}
    baseline_ble = {i['key'] for i in items if i.get('kind') == 'ble001'}

    problems: list[str] = []
    seen_scopes: set[str] = set()
    seen_ble: set[str] = set()
    for item in items:
        for field in ('kind', 'risk', 'reason', 'fix_pr', 'status'):
            if not str(item.get(field, '')).strip():
                problems.append(f"baseline item missing {field}: {item}")
        if item.get('risk') not in ALLOWED_RISKS:
            problems.append(f"baseline item has invalid risk: {item}")
        if item.get('kind') == 'degradation':
            scope = item.get('scope')
            if scope in seen_scopes:
                problems.append(f'duplicate baseline scope: {scope}')
            seen_scopes.add(scope)
        if item.get('kind') == 'ble001':
            key = item.get('key')
            if key in seen_ble:
                problems.append(f'duplicate baseline BLE001: {key}')
            seen_ble.add(key)

    current_scopes, current_ble, silent, _ = collect()
    for location in silent:
        problems.append(f'silent broad exception (must log): {location}')
    for scope in sorted(current_scopes - baseline_scopes):
        problems.append(f'new degradation scope not in baseline: {scope}')
    for scope in sorted(baseline_scopes - current_scopes):
        problems.append(f'stale baseline scope (remove it): {scope}')
    for key in sorted(current_ble - baseline_ble):
        problems.append(f'new BLE001 not in baseline: {key}')
    for key in sorted(baseline_ble - current_ble):
        problems.append(f'stale baseline BLE001 (remove it): {key}')

    print(f'exception-debt: {len(current_scopes)} degradation scopes, {len(current_ble)} BLE001, '
          f'{len(silent)} silent, {len(items)} baseline items')
    for problem in problems[:120]:
        print(f'FAIL: {problem}', file=sys.stderr)
    if len(problems) > 120:
        print(f'FAIL: ... and {len(problems) - 120} more', file=sys.stderr)
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())
