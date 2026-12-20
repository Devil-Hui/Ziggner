"""Meta-gate: prove that the repo's guards fail on real violations.

A green CI run means nothing if the gate itself is warning-only or its failure
condition is reversed. This script injects known-bad inputs and asserts each
guard exits non-zero.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]


def load(name: str) -> object:
    path = REPO / 'backend' / 'scripts' / f'{name}.py'
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def check_i18n_gate() -> bool:
    guard = load('check_i18n_keys')
    guard.CALL_RE = type('Fake', (), {'findall': lambda self, text: ['fake.missing.key']})()
    sys.argv = ['check_i18n_keys', str(REPO)]
    code = guard.main()
    return code != 0


def check_hardcoded_text_gate() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / 'web' / 'react' / 'src'
        src.mkdir(parents=True)
        (src / 'Probe.tsx').write_text('export const A = () => <div>Publish now</div>\n', encoding='utf-8')
        (root / 'backend' / 'scripts').mkdir(parents=True)
        (root / 'backend' / 'scripts' / 'hardcoded_ui_text_baseline.txt').write_text('', encoding='utf-8')
        guard = load('check_hardcoded_ui_text')
        guard.REPO = root
        guard.SRC = src
        guard.BASELINE = root / 'backend' / 'scripts' / 'hardcoded_ui_text_baseline.txt'
        return guard.main() != 0


def check_eslint_gate() -> bool:
    web = REPO / 'web' / 'react'
    probe = '<div>新品上架</div>\n'
    local_eslint = web / 'node_modules' / '.bin' / ('eslint.cmd' if os.name == 'nt' else 'eslint')
    cmd = [str(local_eslint), '--stdin', '--stdin-filename', 'src/__probe__.tsx'] if local_eslint.exists() else ['npx', 'eslint', '--stdin', '--stdin-filename', 'src/__probe__.tsx']
    result = subprocess.run(cmd, cwd=web, input=probe, capture_output=True, text=True)
    return result.returncode != 0


def check_coverage_gate() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / 'probe_test.py').write_text('def test_probe():\n    assert True\n', encoding='utf-8')
        result = subprocess.run(
            [sys.executable, '-m', 'pytest', '-q', '--cov=probe_test', '--cov-fail-under=101'],
            cwd=tmp, capture_output=True, text=True,
            env={**os.environ, 'PYTEST_DISABLE_PLUGIN_AUTOLOAD': ''},
        )
        return result.returncode != 0


def check_exception_debt_gate() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        backend = root / 'backend'
        (backend / 'scripts').mkdir(parents=True)
        (backend / 'utils').mkdir(parents=True)
        (backend / 'utils' / 'probe.py').write_text(
            'def probe():\n    try:\n        pass\n    except Exception:\n        pass\n',
            encoding='utf-8',
        )
        (backend / 'scripts' / 'exception_debt.json').write_text('{"version": 1, "items": []}', encoding='utf-8')
        guard = load('check_exception_swallows')
        guard.REPO = root
        guard.BACKEND = backend
        guard.BASELINE = backend / 'scripts' / 'exception_debt.json'
        return guard.main() != 0


def main() -> int:
    checks = {
        'i18n unresolved fails': check_i18n_gate,
        'hardcoded UI text fails': check_hardcoded_text_gate,
        'eslint violation fails': check_eslint_gate,
        'coverage threshold fails': check_coverage_gate,
        'exception debt gate fails': check_exception_debt_gate,
    }
    failures: list[str] = []
    for name, check in checks.items():
        try:
            ok = check()
        except Exception as exc:  # noqa: BLE001 - meta-gate must report broken gate
            ok = False
            print(f'META-GATE ERROR {name}: {exc}', file=sys.stderr)
        print(f'meta-gate: {name}: {"PASS" if ok else "FAIL"}')
        if not ok:
            failures.append(name)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
