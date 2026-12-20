"""生产环境部署配置契约 —— 环境变量单一所有者。

背景：未来拓扑为「Cloudflare 全局代理 + 单台后端服务器」。此时
  * 前端与 API 可能同域（相对路径 /api/v1），也可能跨子域；
  * 公网域名不再必然是 *.ziggner.com；
  * 反代在 TLS 终止后回源 HTTP，X-Forwarded-Proto 由上游注入。

因此以下三项必须由环境变量驱动，而不是写死在代码里：
  ALLOWED_HOSTS        —— 允许的 Host（prod.py 已有 fail-closed 守卫）
  CORS_ORIGINS         —— 允许的前端来源
  CSRF_TRUSTED_ORIGINS —— CSRF 可信来源；写死 *.ziggner.com 会让新域名全站 403
  COOKIE_DOMAIN        —— 跨子域 Cookie 域；写死 .ziggner.com 会让新域名登录态丢失

本模块只做「读取 + 规范化 + 合并默认值」，不含业务逻辑。
"""

from __future__ import annotations

import os

# 默认可信来源：保留本仓库既有的 *.ziggner.com 拓扑，作为 env 未配置时的兜底。
# 新增域名应通过环境变量补充，而不是改这里。
DEFAULT_CSRF_TRUSTED_ORIGINS = (
    'https://www.ziggner.com',
    'https://admin.ziggner.com',
    'https://shop.ziggner.com',
    'https://api.ziggner.com',
    'https://ziggner.huigeli666.workers.dev',
)

# 本地开发前端（Vite dev server）经代理访问后端时的 Origin
LOCAL_DEV_ORIGINS = (
    'http://localhost:12700',
    'http://127.0.0.1:12700',
)


def _split_env_list(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(',') if item.strip()]


def resolve_allowed_hosts(raw: str | None = None) -> list[str]:
    """ALLOWED_HOSTS：env 优先；未配置时抛错（保持 prod 的 fail-closed 行为）。"""
    value = raw if raw is not None else os.getenv('ALLOWED_HOSTS', '')
    hosts = _split_env_list(value)
    if not hosts:
        raise RuntimeError('ALLOWED_HOSTS 环境变量未设置！')
    return hosts


def resolve_cors_origins(raw: str | None = None) -> list[str]:
    """CORS：env 优先；未配置时抛错（保持 prod 的 fail-closed 行为）。"""
    value = raw if raw is not None else os.getenv('CORS_ORIGINS', '')
    origins = _split_env_list(value)
    if not origins:
        raise RuntimeError('CORS_ORIGINS 环境变量未设置！')
    return origins


def resolve_csrf_trusted_origins(raw: str | None = None) -> list[str]:
    """CSRF 可信来源：env 覆盖 + 默认来源合并 + 去重（顺序稳定）。

    env 提供 CSRF_TRUSTED_ORIGINS 时，用它覆盖默认集合；未提供时用默认集合。
    无论哪种都保留本地开发来源，避免本地联调被 CSRF 拦截。
    """
    value = raw if raw is not None else os.getenv('CSRF_TRUSTED_ORIGINS', '')
    configured = _split_env_list(value)
    if configured:
        sources = configured
    else:
        sources = list(DEFAULT_CSRF_TRUSTED_ORIGINS)
    for origin in LOCAL_DEV_ORIGINS:
        if origin not in sources:
            sources.append(origin)
    # 去重且保序
    seen: set[str] = set()
    ordered: list[str] = []
    for origin in sources:
        if origin in seen:
            continue
        seen.add(origin)
        ordered.append(origin)
    return ordered


def resolve_cookie_domain(raw: str | None = None) -> str:
    """跨子域 Cookie 域：env COOKIE_DOMAIN 优先；空串表示 host-only。

    单域名部署（新域名不共享子域）时把 COOKIE_DOMAIN 设为空串即可；
    多子域部署时设为父域（如 .example.com）。
    """
    value = raw if raw is not None else os.getenv('COOKIE_DOMAIN', '.ziggner.com')
    return value.strip()
