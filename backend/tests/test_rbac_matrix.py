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
import pytest
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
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
