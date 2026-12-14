"""把 agent-facing 文档中的禁令固化为可执行断言。

背景：rules/spec 类 markdown 会过期且与代码矛盾（实测：权限表文档写 39/35/32 项，
代码真源 PERMISSIONS 为 33 项且已删除 users.read/users.write）。本测试让规则
由代码强制，文档中的对应文字因此可删除。

这些是 unit 级纯静态检查，不依赖 DB/Redis，可在本地与 CI 直接运行：
    cd backend && python -m pytest tests/test_doc_rules.py -m unit -q
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

# 本文件位于仓库外 test/backend/。源码根由 ZIGGNER_BACKEND 指定（CI/容器设置），
# 否则从本文件向上搜索 manage.py + apps/ 的 backend 目录（含 Ziggner/Ziggner/backend）。
def _find_backend() -> Path:
    import os
    env = os.getenv('ZIGGNER_BACKEND')
    if env and (Path(env) / 'manage.py').exists():
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for base in [here.parent, *here.parents]:
        if (base / 'manage.py').exists() and (base / 'apps').is_dir():
            return base
        for rel in ('backend', 'Ziggner/Ziggner/backend', 'Ziggner/backend'):
            cand = base / rel
            if (cand / 'manage.py').exists() and (cand / 'apps').is_dir():
                return cand
    raise RuntimeError('找不到 backend/ 源码根；请设置 ZIGGNER_BACKEND 环境变量')


BACKEND = _find_backend()
REPO = BACKEND.parent

pytestmark = pytest.mark.unit


def _read(rel: str) -> str:
    p = REPO / rel
    assert p.exists(), f'缺少文件: {rel}'
    return p.read_text(encoding='utf-8', errors='replace')


# ── R1: RBAC 权限注册表是唯一真源，无幽灵权限 ──
def test_rbac_no_ghost_permissions():
    """DEFAULT_ROLE_PERMS 引用的每个 code 都必须在 PERMISSIONS 注册。"""
    src = _read('backend/apps/rbac/constants.py')
    tree = ast.parse(src)
    registered: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'Perm':
            if node.args and isinstance(node.args[0], ast.Constant):
                registered.add(node.args[0].value)
    assert registered, '未能从 PERMISSIONS 解析出任何权限点'

    for dead in ('users.read', 'users.write'):
        assert dead not in registered, (
            f'死权限 {dead} 复活了：文档仍可能声称它有效，但代码已在 D4 移除'
        )

    # 默认授权种子不得引用未注册 code
    for role, perms in (
        ('ops', ['rbac.matrix.read', 'rbac.user.read', 'rbac.audit.read']),
        ('leader', ['goods.spu.audit', 'order.ship']),
        ('member', ['goods.spu.read', 'cs.message.write']),
    ):
        for code in perms:
            assert code in registered, f'{role} 默认授权引用了未注册权限 {code}'


# ── R2: 依赖版本钉死（文档"勿升级 channels/redis"可删）──
@pytest.mark.parametrize('pkg,version', [
    ('channels', '4.2.0'),
    ('channels_redis', '4.2.0'),
    ('redis', '5.0.1'),
])
def test_pinned_dependency_versions(pkg: str, version: str):
    req = _read('backend/requirements/base.txt')
    pat = re.compile(rf'^{re.escape(pkg)}(?:\[[^\]]+\])?==([^\s#]+)', re.M)
    m = pat.search(req)
    assert m, f'{pkg} 未以 == 钉死版本'
    assert m.group(1) == version, f'{pkg} 被改为 {m.group(1)}，应为 {version}'


# ── R3: WS 基址必须由代码消费 VITE_WS_URL（上游改为 CF Pages 构建变量注入）──
def test_chat_uses_ws_env_not_same_origin():
    # CF Pages 不代理同源 WS；三个聊天入口必须引用 import.meta.env.VITE_WS_URL。
    for rel in (
        'web/react/src/pages/Chat/Chat.tsx',
        'web/react/src/pages/Admin/AdminChatDetail.tsx',
        'web/react/src/pages/Profile/components/SupportPanel.tsx',
    ):
        src = _read(rel)
        assert 'VITE_WS_URL' in src, (
            f'{rel} 未使用 VITE_WS_URL——同源 WS 在 CF Pages 下永不握手'
        )


# ── R4: 勿回退 Virtuoso（文档禁令 + package.json 残留依赖）──
def test_no_virtuoso_dependency():
    pkg = _read('web/react/package.json')
    assert 'react-virtuoso' not in pkg, (
        'react-virtuoso 依赖仍在：文档说勿回退但无机制，本测试即机制'
    )


# ── R5: API 全量 v1，无旧路径硬编码 ──
def test_no_legacy_api_paths():
    for rel, pat in [
        ('backend/utils/exception_middleware.py', r"'/api/[a-z][^']*'"),
    ]:
        src = _read(rel)
        allowed = {"'/api/schema/'"}  # OpenAPI 文档端点，非业务 API
        hits = [
            m.group(0) for m in re.finditer(pat, src)
            if '/api/v1' not in m.group(0) and m.group(0) not in allowed
        ]
        assert not hits, f'{rel} 存在旧 /api/ 路径: {hits}'


# ── R6: 上传不得手写 multipart Content-Type（丢 boundary）──
def test_no_manual_multipart_content_type():
    for rel in ['web/react/src/api/request.ts',
                'web/react/src/api/chat.ts',
                'web/react/src/components/layout/Navigation/Navigation.tsx']:
        src = _read(rel)
        code_lines = [
            line for line in src.splitlines()
            if 'multipart/form-data' in line and 'Content-Type' in line
            and not line.strip().startswith(('//', '*'))
        ]
        assert not code_lines, f'{rel} 手动设置了 multipart Content-Type: {code_lines}'


# ── R7: 容器重建不得自动创建超管 ──
def test_no_default_superuser_in_prod_compose():
    compose = _read('docker-compose.prod.yml')
    assert 'DJANGO_SUPERUSER_PASSWORD' not in compose, (
        '生产 compose 注入了默认超管变量，违反"容器重建不自动建超管"'
    )
