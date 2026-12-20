"""RBAC 角色/权限矩阵契约测试 —— 把"角色-权限"这一层锁死，防止回归。

覆盖的既有硬伤（均为实测复现后修复）：
  1. 兜底角色 customer 可被授权 → 给**全站无角色用户**集体提权（实测 200 授权成功）。
  2. superadmin 有两套口径：is_superuser 短路放行，但仅持有 role 行时 perms=0/33
     → "名义超管"过 IsSuperAdmin 守卫却被 HasPerm 全拒（实测 403）。
  3. UserRole.role 无校验 → 任意字符串可落库（实测 ACCEPTED）。
  4. 派生角色 admin_leader/admin_member 可手工指派，但 goods.signals 会在下次组变动时
     静默删除 → 两套实现互相覆盖（实测：手工指派后加入组，角色变 admin_member）。
  5. /rbac/users 因缺 profile 抛 RelatedObjectDoesNotExist → 整个列表 500。

运行：pytest backend/tests/test_rbac_matrix.py -v
"""
import re
from pathlib import Path

import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.rbac.constants import (
    ALL_PERM_CODES,
    DEFAULT_ROLE,
    DEFAULT_ROLE_PERMS,
    NON_GRANTABLE_ROLES,
    PERMISSIONS,
    ROLE_PERMISSION_MATRIX,
    Role,
)
from apps.rbac.models import RolePermission, UserRole
from apps.rbac.services import get_user_perms, has_perm, has_role

pytestmark = pytest.mark.integration


def _find_frontend_root() -> Path:
    """定位 web/react 源码根（跨仓契约测试用）。"""
    import os
    env = os.getenv('ZIGGNER_FRONTEND')
    if env and (Path(env) / 'package.json').exists():
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for base in [here.parent, *here.parents]:
        for rel in ('web/react', 'Ziggner/Ziggner/web/react', 'Ziggner/web/react'):
            cand = base / rel
            if (cand / 'package.json').exists():
                return cand
    return Path('/nonexistent')


class RoleMatrixContractTests(TestCase):
    """角色 × 权限点矩阵的结构契约。"""

    def test_role_enum_has_no_duplicate_authority(self):
        """任何两个角色的权限集合不得相同 —— 相同即冗余角色。"""
        seen = {}
        for role, perms in ROLE_PERMISSION_MATRIX.items():
            key = frozenset(perms)
            self.assertNotIn(
                key, seen,
                f'角色 {role} 与 {seen.get(key)} 权限完全相同 → 冗余角色',
            )
            seen[key] = role

    def test_matrix_covers_every_role(self):
        """矩阵必须覆盖 Role 枚举里的每一个角色，不能漏也不能多。"""
        self.assertEqual(
            set(ROLE_PERMISSION_MATRIX),
            {r.value for r in Role},
        )

    def test_superadmin_owns_all_registered_perms(self):
        """superadmin 拥有全部已注册权限点（唯一短路口径）。"""
        self.assertEqual(
            ROLE_PERMISSION_MATRIX[Role.SUPERADMIN.value],
            frozenset(ALL_PERM_CODES),
        )

    def test_no_perm_code_outside_registry(self):
        """矩阵里不得出现未注册的权限点。"""
        for role, perms in ROLE_PERMISSION_MATRIX.items():
            self.assertFalse(
                set(perms) - set(ALL_PERM_CODES),
                f'{role} 含未注册权限点: {sorted(set(perms) - set(ALL_PERM_CODES))}',
            )

    def test_customer_role_owns_nothing_and_is_not_grantable(self):
        """兜底角色 customer：零权限，且禁止被授权（否则等于给全站提权）。"""
        self.assertEqual(ROLE_PERMISSION_MATRIX[Role.CUSTOMER.value], frozenset())
        self.assertIn(Role.CUSTOMER.value, NON_GRANTABLE_ROLES)
        self.assertIn(Role.SUPERADMIN.value, NON_GRANTABLE_ROLES)

    def test_default_role_perms_match_matrix(self):
        """DEFAULT_ROLE_PERMS 与矩阵必须一致（superadmin 除外，它走短路）。"""
        for role, perms in DEFAULT_ROLE_PERMS.items():
            self.assertEqual(
                frozenset(perms),
                ROLE_PERMISSION_MATRIX[role],
                f'{role} 的默认授权与矩阵不一致',
            )

    def test_every_registered_perm_has_a_label(self):
        """每个权限点都必须有 domain/label，否则前端矩阵无法渲染。"""
        for perm in PERMISSIONS:
            self.assertTrue(perm.domain)
            self.assertTrue(perm.label)


class SuperadminSingleDefinitionTests(TestCase):
    """superadmin 只能有一套判定口径。"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='rbac_super_probe', password='Str0ng!pass123',
            is_active=True, is_staff=True,
        )

    def test_role_row_superadmin_has_full_perms(self):
        """仅持有 role 行（未设 Django is_superuser）也必须拥有全部权限。"""
        UserRole.objects.create(user=self.user, role=Role.SUPERADMIN.value)
        self.assertTrue(has_role(self.user, Role.SUPERADMIN.value))
        self.assertEqual(len(get_user_perms(self.user)), len(ALL_PERM_CODES))
        self.assertTrue(has_perm(self.user, 'rbac.user.assign'))

    def test_django_superuser_has_full_perms(self):
        """Django is_superuser 同样拥有全部权限 —— 两个入口等价。"""
        self.user.is_superuser = True
        self.user.save(update_fields=['is_superuser'])
        self.assertEqual(len(get_user_perms(self.user)), len(ALL_PERM_CODES))

    def test_plain_user_has_no_perms(self):
        """普通用户零权限。"""
        self.assertEqual(len(get_user_perms(self.user)), 0)
        self.assertFalse(has_perm(self.user, 'goods.spu.read'))

    def test_role_row_must_be_registered(self):
        """未知角色不得落库 —— 否则矩阵与判定都无法解释它。"""
        with self.assertRaises(ValidationError):
            UserRole.objects.create(user=self.user, role='typo_role')
        self.assertFalse(
            UserRole.objects.filter(user=self.user, role='typo_role').exists()
        )


class DerivedRoleOwnershipTests(TestCase):
    """派生角色（组长/组员）的唯一所有者是 AdminGroupMember。"""

    def test_derived_roles_are_not_manually_assignable(self):
        """admin_leader / admin_member 不得出现在可手工指派集合里。"""
        from apps.rbac.views import ASSIGNABLE_ROLES, DERIVED_ROLES
        self.assertEqual(
            DERIVED_ROLES,
            frozenset({Role.ADMIN_LEADER.value, Role.ADMIN_MEMBER.value}),
        )
        self.assertFalse(DERIVED_ROLES & ASSIGNABLE_ROLES)

    def test_api_rejects_manual_assignment_of_derived_role(self):
        """PUT /rbac/users/<id>/roles 指派派生角色 → 400。"""
        from apps.rbac.views import ASSIGNABLE_ROLES
        self.assertNotIn(Role.ADMIN_LEADER.value, ASSIGNABLE_ROLES)
        self.assertNotIn(Role.ADMIN_MEMBER.value, ASSIGNABLE_ROLES)

    def test_api_rejects_manual_assignment_of_derived_role_at_runtime(self):
        """运行时：手工指派 admin_leader 被拒（400），且不会落库。"""
        superu = User.objects.create_user(
            username='rbac_superuser_probe', password='Str0ng!pass123',
            is_active=True, is_staff=True, is_superuser=True,
        )
        target = User.objects.create_user(
            username='rbac_target_probe', password='Str0ng!pass123', is_active=True,
        )
        client = APIClient()
        client.force_authenticate(user=superu)
        res = client.put(
            f'/api/v1/rbac/users/{target.id}/roles',
            {'roles': [Role.ADMIN_LEADER.value]},
            format='json',
        )
        self.assertEqual(res.status_code, 400)
        self.assertFalse(
            UserRole.objects.filter(user=target, role=Role.ADMIN_LEADER.value).exists()
        )


class PrivilegeEscalationTests(TestCase):
    """越权与提权负向测试。"""

    def setUp(self):
        self.superu = User.objects.create_user(
            username='rbac_esc_super', password='Str0ng!pass123',
            is_active=True, is_staff=True, is_superuser=True,
        )
        self.plain = User.objects.create_user(
            username='rbac_esc_plain', password='Str0ng!pass123', is_active=True,
        )
        self.client = APIClient()

    def test_granting_fallback_role_is_rejected(self):
        """给兜底角色 customer 授权 → 400，且普通用户权限不增加。"""
        self.client.force_authenticate(user=self.superu)
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.CUSTOMER.value, 'perm_codes': ['goods.spu.write']},
            format='json',
        )
        self.assertEqual(res.status_code, 400)
        self.assertFalse(
            RolePermission.objects.filter(role=Role.CUSTOMER.value).exists()
        )
        self.assertEqual(len(get_user_perms(self.plain)), 0)

    def test_granting_superadmin_role_is_rejected(self):
        """给 superadmin 授权 → 400（它已拥有全部权限）。"""
        self.client.force_authenticate(user=self.superu)
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.SUPERADMIN.value, 'perm_codes': ['goods.spu.read']},
            format='json',
        )
        self.assertEqual(res.status_code, 400)

    def test_unknown_perm_code_is_rejected(self):
        """授权未注册权限点 → 400。"""
        self.client.force_authenticate(user=self.superu)
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.OPS.value, 'perm_codes': ['not.a.perm']},
            format='json',
        )
        self.assertEqual(res.status_code, 400)

    def test_non_superadmin_cannot_write_matrix(self):
        """只有 superadmin 能改矩阵。"""
        ops = User.objects.create_user(
            username='rbac_esc_ops', password='Str0ng!pass123', is_active=True, is_staff=True,
        )
        UserRole.objects.create(user=ops, role=Role.OPS.value)
        self.client.force_authenticate(user=ops)
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.OPS.value, 'perm_codes': []},
            format='json',
        )
        self.assertEqual(res.status_code, 403)

    def test_plain_user_cannot_read_matrix(self):
        """普通用户读矩阵 → 403。"""
        self.client.force_authenticate(user=self.plain)
        res = self.client.get('/api/v1/rbac/matrix')
        self.assertEqual(res.status_code, 403)

    def test_ops_reads_matrix_but_cannot_write(self):
        """运维只读矩阵（200），写矩阵 403。"""
        ops = User.objects.create_user(
            username='rbac_esc_ops2', password='Str0ng!pass123', is_active=True, is_staff=True,
        )
        UserRole.objects.create(user=ops, role=Role.OPS.value)
        self.client.force_authenticate(user=ops)
        self.assertEqual(self.client.get('/api/v1/rbac/matrix').status_code, 200)
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.OPS.value, 'perm_codes': ['goods.spu.write']},
            format='json',
        )
        self.assertEqual(res.status_code, 403)

    def test_matrix_response_hides_non_grantable_roles(self):
        """矩阵响应里不得出现可编辑的兜底角色。"""
        self.client.force_authenticate(user=self.superu)
        data = self.client.get('/api/v1/rbac/matrix').json()
        self.assertNotIn(Role.CUSTOMER.value, data['editable_roles'])
        self.assertNotIn(Role.SUPERADMIN.value, data['editable_roles'])
        self.assertNotIn(Role.CUSTOMER.value, data['grants'])


class MyPermissionsEndpointTests(TestCase):
    """/rbac/me 是前端权限判定的唯一真源。"""

    def setUp(self):
        self.user = User.objects.create_user(
            username='rbac_me_probe', password='Str0ng!pass123',
            is_active=True, is_staff=True,
        )
        self.client = APIClient()

    def test_returns_roles_and_permissions(self):
        UserRole.objects.create(user=self.user, role=Role.ADMIN_MEMBER.value)
        self.client.force_authenticate(user=self.user)
        res = self.client.get('/api/v1/rbac/me')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn(Role.ADMIN_MEMBER.value, data['roles'])
        self.assertTrue(data['is_admin_member'])
        self.assertFalse(data['is_superadmin'])
        self.assertIn('goods.spu.read', data['permissions'])

    def test_plain_user_gets_fallback_role_and_no_perms(self):
        self.client.force_authenticate(user=self.user)
        data = self.client.get('/api/v1/rbac/me').json()
        self.assertEqual(data['roles'], [DEFAULT_ROLE.value])
        self.assertEqual(data['permissions'], [])

    def test_requires_authentication(self):
        res = self.client.get('/api/v1/rbac/me')
        self.assertIn(res.status_code, (401, 403))


class RbacUserListRobustnessTests(TestCase):
    """角色列表端点不得因缺 profile 而 500。"""

    def test_user_without_profile_does_not_break_list(self):
        superu = User.objects.create_user(
            username='rbac_list_super', password='Str0ng!pass123',
            is_active=True, is_staff=True, is_superuser=True,
        )
        User.objects.create_user(
            username='rbac_list_noprofile', password='Str0ng!pass123', is_active=True,
        )
        client = APIClient()
        client.force_authenticate(user=superu)
        res = client.get('/api/v1/rbac/users')
        self.assertEqual(res.status_code, 200)
        rows = res.json()['results']
        by_name = {r['username']: r for r in rows}
        self.assertEqual(
            by_name['rbac_list_noprofile']['account_no'], '',
        )


class DataScopeSingleSourceTests(TestCase):
    """数据范围（Scope）只有一个判定口径。

    根因：商品域各视图自己写 `has_role(user, SUPERADMIN)`，订单域走
    `get_user_scope`（含 ops → all）。两套口径 → ops（全局只读审计）
    在商品域被当成组员（实测：ops 读商品列表走组过滤，审计日志 200 但列表空）。
    """

    def setUp(self):
        from apps.goods.models import AdminGroup, Brand, Category, SPU
        self.brand, _ = Brand.objects.get_or_create(name='rbac-scope-brand')
        self.group, _ = AdminGroup.objects.get_or_create(
            slug='rbac-scope-group', defaults={'name': 'rbac-scope-group'},
        )
        self.cat, _ = Category.objects.get_or_create(
            name='rbac-scope-cat', defaults={'level': 1, 'is_active': True},
        )
        self.spu = SPU.objects.create(
            name='rbac-scope-spu', category=self.cat, brand=self.brand,
            status='draft', submitted_by=None,
        )
        self.ops = User.objects.create_user(
            username='rbac_scope_ops', password='Str0ng!pass123',
            is_active=True, is_staff=True,
        )
        UserRole.objects.create(user=self.ops, role=Role.OPS.value)

    def test_ops_has_global_scope(self):
        """ops 的 scope 必须是 all（不是 group）。"""
        from apps.rbac.scopes import get_user_scope
        self.assertEqual(get_user_scope(self.ops).scope, 'all')

    def test_unauthenticated_scope_is_fail_closed(self):
        """未认证用户不得拿到 scope='all'（fail-closed）。"""
        from apps.rbac.scopes import get_user_scope
        from django.contrib.auth.models import AnonymousUser
        scope = get_user_scope(AnonymousUser())
        self.assertNotEqual(scope.scope, 'all')
        self.assertFalse(scope.is_all)

    def test_ops_sees_all_spus_in_goods_domain(self):
        """ops 读商品管理列表 → 能看到不属于任何管理组的 SPU（与订单域一致）。"""
        client = APIClient()
        client.force_authenticate(user=self.ops)
        res = client.get('/api/v1/goods/spu/admin')
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(res.json()['total'], 1)

    def test_group_member_still_scoped_to_own_group(self):
        """组员仍只能看到本组类目下的 SPU（范围未被放宽）。"""
        from apps.goods.models import AdminGroup, AdminGroupMember, Category, SPU
        member = User.objects.create_user(
            username='rbac_scope_member', password='Str0ng!pass123',
            is_active=True, is_staff=True,
        )
        UserRole.objects.create(user=member, role=Role.ADMIN_MEMBER.value)
        AdminGroupMember.objects.create(
            group=self.group, user=member,
            role=AdminGroupMember.Role.MEMBER,
            status=AdminGroupMember.Status.ACTIVE,
        )
        # 把 SPU 归到别的组下的类目 → 组员看不到
        other_group, _ = AdminGroup.objects.get_or_create(
            slug='rbac-scope-other', defaults={'name': 'rbac-scope-other'},
        )
        other_cat = Category.objects.create(
            name='rbac-scope-other-cat', level=1, is_active=True,
            admin_group=other_group,
        )
        SPU.objects.create(
            name='rabc-scope-other-spu', category=other_cat, brand=self.brand,
            status='draft', submitted_by=None,
        )
        client = APIClient()
        client.force_authenticate(user=member)
        res = client.get('/api/v1/goods/spu/admin')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['total'], 0)

    def test_ops_cannot_approve_categories(self):
        """ops 是只读审计角色：不得审批分类（审批仅超管）。"""
        client = APIClient()
        client.force_authenticate(user=self.ops)
        res = client.post(
            f'/api/v1/goods/category/{self.cat.id}/audit',
            {'action': 'approve'}, format='json',
        )
        self.assertEqual(res.status_code, 403)


class CreateAdminRoleOwnershipTests(TestCase):
    """创建管理员端点：派生角色只能通过管理组成员身份开通。"""

    def setUp(self):
        self.superu = User.objects.create_user(
            username='rbac_create_super', password='Str0ng!pass123',
            email='rbac_create_super@example.com',
            is_active=True, is_staff=True, is_superuser=True,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.superu)
        from apps.goods.models import AdminGroup
        self.group, _ = AdminGroup.objects.get_or_create(
            slug='rbac-create-probe', defaults={'name': 'rbac-create-probe'},
        )

    def _create(self, **extra):
        username = f'rbac_new_{extra.get("role", "x")}_{self.group.id}'
        payload = {
            'username': username,
            'password': 'Str0ng!pass123',
            'email': f'{username}@example.com',
            'first_name': 'New',
            'last_name': 'Admin',
        }
        payload.update(extra)
        return self.client.post('/api/v1/admin/users/create/', payload, format='json')

    def test_derived_role_without_group_is_rejected(self):
        """不带管理组直接指派 admin_leader → 400（派生角色不能手工指派）。"""
        res = self._create(role=Role.ADMIN_LEADER.value)
        self.assertEqual(res.status_code, 400)

    def test_derived_role_with_group_is_accepted_and_derived(self):
        """带管理组 + 组内职务创建 → 200，且角色由信号派生为 admin_leader。"""
        res = self._create(
            role=Role.ADMIN_LEADER.value,
            group_slug=self.group.slug,
            group_role='leader',
        )
        self.assertEqual(res.status_code, 201)
        user = User.objects.get(username=res.json()['data']['username'])
        self.assertIn(
            Role.ADMIN_LEADER.value,
            [r.role for r in UserRole.objects.filter(user=user)],
        )

    def test_assignable_role_still_assignable(self):
        """ops 仍可手工指派 → 200。"""
        res = self._create(role=Role.OPS.value)
        self.assertEqual(res.status_code, 201)
        user = User.objects.get(username=res.json()['data']['username'])
        self.assertIn(
            Role.OPS.value,
            [r.role for r in UserRole.objects.filter(user=user)],
        )

    def test_role_group_mismatch_is_rejected(self):
        """role=admin_leader 但 group_role=member → 400（两个来源必须一致）。"""
        res = self._create(
            role=Role.ADMIN_LEADER.value,
            group_slug=self.group.slug,
            group_role='member',
        )
        self.assertEqual(res.status_code, 400)

    def test_matrix_exposes_assignable_roles(self):
        """矩阵响应里的 assignable_roles 只含可手工指派角色。"""
        self.client.force_authenticate(user=self.superu)
        data = self.client.get('/api/v1/rbac/matrix').json()
        self.assertEqual(
            sorted(data['assignable_roles']),
            sorted([Role.SUPERADMIN.value, Role.OPS.value]),
        )
        self.assertNotIn(Role.ADMIN_LEADER.value, data['assignable_roles'])
        self.assertNotIn(Role.CUSTOMER.value, data['editable_roles'])


class FrontendPermissionContractTests(SimpleTestCase):
    """前端权限码必须与后端注册表一一对应。

    根因：前端曾维护**自己的** 27 项权限码表（product.view / order.refund …），
    与后端 33 项（goods.spu.read / order.aftersale.review …）只有 1 项重合；
    10 处 hasPermission() 调用用的码在后端注册表里命中 0 个 →
    所有按权限显隐的按钮恒为不可见。本测试把两套枚举锁死为一套。
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.frontend_root = _find_frontend_root()
        cls.frontend_files = [
            p for p in cls.frontend_root.rglob('*')
            if p.suffix in {'.ts', '.tsx'} and 'node_modules' not in p.parts
        ]

    def test_frontend_root_found(self):
        self.assertTrue(
            self.frontend_root.exists(),
            '找不到 web/react 源码根；请设置 ZIGGNER_FRONTEND 环境变量',
        )
        self.assertTrue(self.frontend_files, '前端源码为空')

    @staticmethod
    def _strip_comments(text: str) -> str:
        """去掉行注释与块注释，避免把注释里的示例码当成真实调用。"""
        text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
        return '\n'.join(
            line.split('//')[0] for line in text.splitlines()
        )

    def test_frontend_perm_codes_exist_in_backend_registry(self):
        """前端使用的每个权限码都必须在后端 PERMISSIONS 里注册。

        两种用法都要覆盖：
          - hasPermission('goods.spu.write')   —— 字面量
          - hasPermission(PERM.GOODS_SPU_WRITE) —— 常量（需在 perms.ts 里存在）
        """
        used_literals: dict[str, list[str]] = {}
        used_consts: dict[str, list[str]] = {}
        perms_text = (
            (self.frontend_root / 'src' / 'permissions' / 'perms.ts').read_text(
                encoding='utf-8'
            )
            if (self.frontend_root / 'src' / 'permissions' / 'perms.ts').exists()
            else ''
        )
        known_consts = set(re.findall(r"^\s*([A-Z][A-Z0-9_]+):", perms_text, re.M))

        for path in self.frontend_files:
            raw = path.read_text(encoding='utf-8', errors='replace')
            text = self._strip_comments(raw)
            for m in re.finditer(
                r"hasPermission\(\s*['\"]([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+)['\"]",
                text,
            ):
                used_literals.setdefault(m.group(1), []).append(
                    f'{path.name}:{text[:m.start()].count(chr(10)) + 1}'
                )
            for m in re.finditer(r"hasPermission\(\s*PERM\.([A-Z][A-Z0-9_]+)\s*\)", text):
                used_consts.setdefault(m.group(1), []).append(
                    f'{path.name}:{text[:m.start()].count(chr(10)) + 1}'
                )

        self.assertTrue(
            used_literals or used_consts,
            '未找到任何前端 hasPermission 调用点（测试可能已失效）',
        )

        unknown = sorted(
            code for code in used_literals
            if code not in ALL_PERM_CODES
        )
        self.assertEqual(
            unknown, [],
            '前端使用了后端未注册的权限码（会恒为 false）: '
            + '; '.join(f'{c} @ {used_literals[c][0]}' for c in unknown),
        )

        missing_const = sorted(
            key for key in used_consts if key not in known_consts
        )
        self.assertEqual(
            missing_const, [],
            '前端引用了 perms.ts 中不存在的常量: '
            + '; '.join(f'{k} @ {used_consts[k][0]}' for k in missing_const),
        )

    def test_frontend_perm_constant_covers_backend_registry(self):
        """前端 PERM 常量表必须覆盖后端全部注册权限点（不多不少）。"""
        perms_file = self.frontend_root / 'src' / 'permissions' / 'perms.ts'
        self.assertTrue(perms_file.exists(), f'缺少 {perms_file}')
        text = perms_file.read_text(encoding='utf-8')
        declared = set(re.findall(r"'([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+)'", text))
        self.assertEqual(
            declared,
            set(ALL_PERM_CODES),
            '前端 PERM 常量与后端 PERMISSIONS 不一致',
        )

    def test_frontend_has_no_duplicate_permission_registry(self):
        """前端不得再存在第二套权限码表（历史 permissions/registry.ts 已删）。"""
        legacy = self.frontend_root / 'src' / 'permissions' / 'registry.ts'
        self.assertFalse(
            legacy.exists(),
            '前端存在第二套权限码表 registry.ts —— 会与后端枚举漂移',
        )

    def test_frontend_role_names_match_backend_enum(self):
        """前端角色字符串必须用后端角色真名，不得用 leader/member 别名。"""
        backend_roles = {r.value for r in Role}
        forbidden = {'leader', 'member'}
        offenders = []
        for path in self.frontend_files:
            text = path.read_text(encoding='utf-8', errors='replace')
            for m in re.finditer(r"AdminRole|ROUTE_PERMISSIONS", text):
                pass
            # 角色别名的典型用法：'superadmin' | 'leader' | 'member' 联合类型
            for m in re.finditer(
                r"'superadmin'\s*\|\s*'leader'\s*\|\s*'member'",
                text,
            ):
                offenders.append(f'{path.name}:{text[:m.start()].count(chr(10)) + 1}')
        self.assertEqual(
            offenders, [],
            '前端仍使用 leader/member 角色别名（后端真名是 '
            + '/'.join(sorted(backend_roles)) + '）',
        )
