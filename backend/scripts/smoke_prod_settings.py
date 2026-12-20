"""Fresh-clone production settings smoke test.

Run in a temporary clone so local files cannot mask missing assets or config.
Checks deploy config, collectstatic, and WSGI import under prod settings.
"""
from __future__ import annotations

import os
import subprocess
import sys
import shutil
import tempfile
from pathlib import Path

REPO = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]


def run(cmd: list[str], cwd: Path, env: dict[str, str]) -> None:
    result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        print(f'FAIL: {" ".join(cmd)}', file=sys.stderr)
        print(result.stdout[-2000:], file=sys.stderr)
        print(result.stderr[-2000:], file=sys.stderr)
        raise SystemExit(result.returncode)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / 'repo'
        if shutil.which('git'):
            subprocess.run(
                ['git', 'clone', '--no-hardlinks', '--quiet', str(REPO), str(clone)],
                check=True,
            )
        else:
            shutil.copytree(
                REPO, clone,
                ignore=shutil.ignore_patterns('.git', 'node_modules', 'dist', '__pycache__', '.pytest_cache'),
            )
        env = {
            **os.environ,
            'DJANGO_SETTINGS_MODULE': 'project.config.settings.prod',
            'DJANGO_SECRET_KEY': 'smoke-only-secret-key',
            'ALLOWED_HOSTS': 'localhost,127.0.0.1',
            'CORS_ORIGINS': 'http://localhost',
            'FILE_STORAGE': 'local',
            'STATIC_ROOT': str(Path(tmp) / 'static'),
            'DB_ENGINE': 'django.db.backends.sqlite3',
            'DB_NAME': str(Path(tmp) / 'smoke.sqlite3'),
            'REDIS_URL': 'redis://127.0.0.1:6379/15',
            'REDIS_SLAVE_URL': 'redis://127.0.0.1:6379/15',
            'CELERY_BROKER_URL': 'redis://127.0.0.1:6379/15',
        }
        backend = clone / 'backend'
        run([sys.executable, 'manage.py', 'check', '--deploy'], backend, env)
        run([sys.executable, 'manage.py', 'collectstatic', '--noinput'], backend, env)
        run([sys.executable, '-c', 'import project.wsgi; print("wsgi-ok")'], backend, env)
    print('prod-smoke: PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
