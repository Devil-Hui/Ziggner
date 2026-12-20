"""部署配置契约回归 —— 未来 Cloudflare+单机部署的前置门禁。

覆盖：
1. ALLOWED_HOSTS / CORS_ORIGINS 缺失 → 启动即失败（fail-closed，不静默放行）
2. CSRF_TRUSTED_ORIGINS / COOKIE_DOMAIN 由 env 决定，不再写死 *.ziggner.com
3. .env.example 的键名与代码实际读取的键名一致（防止照抄模板启动失败）

运行：pytest backend/tests/test_deploy_config.py -v
"""
import re
from pathlib import Path

import pytest
from django.test import SimpleTestCase, override_settings

from project.config.settings.deploy_contract import (
    DEFAULT_CSRF_TRUSTED_ORIGINS,
    LOCAL_DEV_ORIGINS,
    resolve_allowed_hosts,
    resolve_cookie_domain,
    resolve_cors_origins,
    resolve_csrf_trusted_origins,
)

pytestmark = pytest.mark.unit

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent

# 代码读取环境变量的两种写法
ENV_READ_RE = re.compile(
    r"""(?:os\.getenv|os\.environ\.get)\(\s*['"]([A-Z][A-Z0-9_]*)['"]"""
    r"""|os\.environ\[\s*['"]([A-Z][A-Z0-9_]*)['"]\s*\]"""
)
# 允许不出现在 .env.example 的键：仅由前端/构建期消费，或为可选参数
EXAMPLE_OPTIONAL_KEYS = {
    'VITE_API_URL', 'VITE_WS_URL', 'VITE_TURNSTILE_SITE_KEY', 'VITE_ENABLE_CREEM_PAYMENT',
    'VITE_PROXY_TARGET', 'VITE_WS_PROXY_TARGET', 'VITE_API_BASE',
    'APP_VERSION', 'GIT_COMMIT', 'DEL_ENV', 'DJANGO_DEV_ALLOWED_HOSTS',
    'LOG_SQL', 'LOG_LEVEL', 'PORT', 'DOMAIN', 'PLATFORM_NAME', 'DEFAULT_CURRENCY',
    'MEDIA_PATH', 'STATIC_ROOT', 'LOG_DIR', 'BACKUP_DIR', 'BACKUP_KEEP',
    'OPERATION_LOG_BASE_DIR', 'MEM_LIMIT_MB', 'ASYNC_UPLOAD_ENABLED',
    'API_V1_SUNSET', 'ADMIN_IP_WHITELIST', 'ADMIN_API_RATE_LIMIT',
    'DATA_UPLOAD_MAX_MEMORY_SIZE', 'DATA_UPLOAD_MAX_NUMBER_OF_PARAMS',
    'FILE_UPLOAD_MAX_MEMORY_SIZE', 'GUNICORN_WORKERS', 'GUNICORN_THREADS',
    'GUNICORN_TIMEOUT', 'GUNICORN_BACKLOG', 'GUNICORN_KEEPALIVE',
    'GUNICORN_MAX_REQUESTS', 'GUNICORN_MAX_REQUESTS_JITTER',
    'GUNICORN_WORKER_CLASS', 'GUNICORN_WORKER_TMP_DIR', 'GUNICORN_LOG_LEVEL',
    'CHANNEL_REDIS_URL', 'CELERY_TASK_TIME_LIMIT', 'CELERY_TASK_SOFT_TIME_LIMIT',
    'CELERY_TASK_DEFAULT_QUEUE', 'CELERY_RESULT_EXPIRES',
    'CELERY_WORKER_MAX_TASKS_PER_CHILD', 'CELERY_WORKER_MAX_MEMORY_PER_CHILD',
    'CELERY_BEAT_PROBE_FILE', 'CELERY_BEAT_PROBE_MODE', 'CELERY_BEAT_PROBE_TOKEN',
    'PAYMENT_PENDING_TTL_MINUTES', 'PAYMENT_GATEWAY_QUERY_INTERVAL',
    'REFUND_RECONCILIATION_BATCH_SIZE', 'REFUND_RECONCILIATION_MAX_ATTEMPTS',
    'RATE_LIMITS', 'THROTTLE_RATES', 'EMAIL_ACCOUNTS', 'EMAIL_ACCOUNT_DAILY_LIMIT',
    'EMAIL_BACKEND', 'EMAIL_PORT', 'EMAIL_USE_SSL', 'EMAIL_USE_TLS',
    'USER_EMAIL_HOST', 'USER_EMAIL_HOST_USER', 'USER_EMAIL_HOST_PASSWORD',
    'USER_EMAIL_PORT', 'USER_EMAIL_USE_SSL', 'USER_EMAIL_USE_TLS',
    'USER_DEFAULT_FROM_EMAIL', 'DEFAULT_FROM_EMAIL',
    'TEMPLATE_PREVIEW_BASE', 'TURNSTILE_VERIFY_TIMEOUT',
    'MEDIA_MAX_FILE_SIZE_MB', 'MEDIA_MAX_IMAGES_PER_SPU',
    'MEDIA_MAX_VIDEOS_PER_SPU', 'MEDIA_MAX_VIDEO_SIZE_MB',
    'SOCIAL_AUTH_FACEBOOK_APP_ID', 'SOCIAL_AUTH_FACEBOOK_SECRET',
    'SOCIAL_AUTH_GOOGLE_CLIENT_ID', 'SOCIAL_AUTH_GOOGLE_SECRET',
    'SOCIAL_AUTH_LINKEDIN_CLIENT_ID', 'SOCIAL_AUTH_LINKEDIN_SECRET',
    'SOCIAL_AUTH_REDIRECT_BASE', 'FILE_STORAGE_ALLOWED_TYPES', 'FILE_STORAGE_MAX_SIZE',
    'OSS_ACCESS_KEY_ID', 'OSS_SECRET_ACCESS_KEY', 'OSS_BUCKET', 'OSS_ENDPOINT',
    'COS_BUCKET', 'COS_REGION', 'COS_SECRET_ID', 'COS_SECRET_KEY',
    'TENCENT_TMT_PROJECT_ID', 'TENCENT_TMT_REGION', 'TENCENT_TMT_SECRET_ID',
    'TENCENT_TMT_SECRET_KEY', 'PAYPAL_BASE_URL',
    'DJANGO_SUPERUSER_USERNAME', 'DJANGO_SUPERUSER_EMAIL', 'DJANGO_SUPERUSER_PASSWORD',
    'DJANGO_SUPERUSER_FORCE_PASSWORD',
}


class DeployConfigFailClosedTests(SimpleTestCase):
    """缺失 ALLOWED_HOSTS / CORS_ORIGINS 必须启动失败，不能静默放行。"""

    def test_allowed_hosts_missing_raises(self):
        with self.assertRaises(RuntimeError):
            resolve_allowed_hosts('')

    def test_allowed_hosts_blank_entries_ignored(self):
        self.assertEqual(resolve_allowed_hosts('a.example.com, ,b.example.com'),
                         ['a.example.com', 'b.example.com'])

    def test_cors_origins_missing_raises(self):
        with self.assertRaises(RuntimeError):
            resolve_cors_origins('')

    def test_cors_origins_parses_comma_list(self):
        self.assertEqual(
            resolve_cors_origins('https://a.example.com,https://b.example.com'),
            ['https://a.example.com', 'https://b.example.com'],
        )


class DeployConfigEnvOwnershipTests(SimpleTestCase):
    """CSRF 来源与 Cookie 域必须由 env 决定（换域名不用改代码）。"""

    def test_csrf_origins_env_overrides_defaults(self):
        origins = resolve_csrf_trusted_origins('https://new.example.com')
        self.assertIn('https://new.example.com', origins)
        # 默认 *.ziggner.com 集合被 env 覆盖，不应残留
        self.assertNotIn('https://www.ziggner.com', origins)

    def test_csrf_origins_falls_back_to_defaults(self):
        origins = resolve_csrf_trusted_origins('')
        for origin in DEFAULT_CSRF_TRUSTED_ORIGINS:
            self.assertIn(origin, origins)

    def test_csrf_origins_always_keeps_local_dev_origins(self):
        origins = resolve_csrf_trusted_origins('https://new.example.com')
        for origin in LOCAL_DEV_ORIGINS:
            self.assertIn(origin, origins)

    def test_csrf_origins_has_no_duplicates(self):
        origins = resolve_csrf_trusted_origins('https://a.example.com,https://a.example.com')
        self.assertEqual(len(origins), len(set(origins)))

    def test_cookie_domain_env_overrides(self):
        self.assertEqual(resolve_cookie_domain('.new.example.com'), '.new.example.com')

    def test_cookie_domain_empty_means_host_only(self):
        self.assertEqual(resolve_cookie_domain(''), '')


class EnvExampleContractTests(SimpleTestCase):
    """.env.example 的键名必须与代码实际读取的一致（照抄模板不能启动失败）。"""

    def _example_keys(self) -> set[str]:
        keys: set[str] = set()
        for line in (REPO / '.env.example').read_text(encoding='utf-8').splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            keys.add(stripped.split('=', 1)[0].strip())
        return keys

    def _code_read_keys(self) -> set[str]:
        keys: set[str] = set()
        for path in BACKEND.rglob('*.py'):
            if '__pycache__' in path.parts:
                continue
            text = path.read_text(encoding='utf-8', errors='replace')
            for match in ENV_READ_RE.finditer(text):
                keys.add(match.group(1) or match.group(2))
        return keys

    def test_example_keys_are_actually_read_by_code(self):
        unknown = self._example_keys() - self._code_read_keys() - EXAMPLE_OPTIONAL_KEYS
        self.assertEqual(unknown, set(), f'.env.example 里的键代码从不读取：{sorted(unknown)}')

    def test_example_documents_required_prod_keys(self):
        keys = self._example_keys()
        for required in ('DJANGO_SECRET_KEY', 'ALLOWED_HOSTS', 'CORS_ORIGINS',
                         'CSRF_TRUSTED_ORIGINS', 'COOKIE_DOMAIN', 'TRUSTED_PROXY_CIDRS'):
            self.assertIn(required, keys, f'.env.example 缺少必需键 {required}')

    def test_example_does_not_use_wrong_key_names(self):
        keys = self._example_keys()
        for wrong in ('SECRET_KEY', 'CORS_ALLOWED_ORIGINS', 'DATABASE_URL'):
            self.assertNotIn(wrong, keys, f'{wrong} 不是代码读取的键名，照抄会导致启动失败')

    def test_example_documents_db_keys_not_database_url(self):
        keys = self._example_keys()
        for required in ('DB_NAME', 'DB_USER', 'DB_PASSWORD', 'DB_HOST', 'DB_PORT'):
            self.assertIn(required, keys)


class CookieDomainMiddlewareTests(SimpleTestCase):
    """中间件必须跟随配置（不能写死 .ziggner.com），否则换域名后 Set-Cookie 打架。"""

    def _middleware(self):
        from utils.cookie_domain_middleware import DynamicCookieDomainMiddleware
        return DynamicCookieDomainMiddleware(lambda request: None)

    def _response(self, host: str):
        from django.http import HttpResponse
        request = type('R', (), {'get_host': lambda self: host})()
        response = HttpResponse()
        response.set_cookie('csrftoken', 'x')
        return self._middleware().process_response(request, response)

    @override_settings(COOKIE_PARENT_DOMAIN='.ziggner.com')
    def test_parent_domain_gets_domain_attribute(self):
        response = self._response('admin.ziggner.com')
        self.assertEqual(response.cookies['csrftoken']['domain'], '.ziggner.com')

    @override_settings(COOKIE_PARENT_DOMAIN='.ziggner.com')
    def test_foreign_host_becomes_host_only(self):
        response = self._response('localhost:12700')
        self.assertNotIn('domain', response.cookies['csrftoken'])

    @override_settings(COOKIE_PARENT_DOMAIN='.new.example.com')
    def test_new_deployment_domain_is_used(self):
        response = self._response('admin.new.example.com')
        self.assertEqual(response.cookies['csrftoken']['domain'], '.new.example.com')

    @override_settings(COOKIE_PARENT_DOMAIN='')
    def test_empty_parent_domain_means_host_only(self):
        response = self._response('admin.new.example.com')
        self.assertNotIn('domain', response.cookies['csrftoken'])
