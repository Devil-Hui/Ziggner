"""ops（运维）只读入口契约测试 —— 把"运维能进后台、但只能看"这一层锁死。

背景（均为实测复现）：
  1. ops 角色此前**不在**后台准入名单里（AdminLoginView 只放行 superadmin /
     admin_leader / admin_member）→ 已分配的只读权限与前端路由全是死代码，
     运维永远拿不到后台会话。
  2. 客服序列化器 `_cs_can_reply()` 里 ops 落到「买家侧：永远可发」分支返回 True
     → 前端据此不禁用输入框，用户填完消息提交才被后端 403，前后端判定矛盾。
  3. "运维只读"此前只是**默认配置恰好如此**（DEFAULT_ROLE_PERMS 里 ops 只有
     *.read），没有任何代码级约束：往 ops 授权一个写权限点即生效。

本文件锁死的不变量：
  A. ops 能登录后台；普通用户不能。
  B. 只读角色只允许持有 *.read 权限点 —— 写入侧（矩阵 PUT）拒绝 + 判定侧
     （get_role_perms）过滤，双保险。
  C. ops 的一切写操作 403，只读操作 200。

运行：pytest backend/tests/test_ops_readonly.py -v
"""
import pytest
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient
from unittest import mock

from apps.rbac.constants import (
    ADMIN_PANEL_ROLES,
    READ_PERM_CODES,
    Role,
    is_readonly_role,
)
from apps.rbac.models import RolePermission, UserRole
from apps.rbac.services import get_user_perms, has_any_role, has_perm

pytestmark = pytest.mark.integration


class OpsAdminAccessTests(TestCase):
    """A. 后台准入：ops 可登录，普通用户不可。"""

    def setUp(self):
        self.ops = User.objects.create_user(
            username='ops_access_ops', password='Str0ng!pass123',
            email='ops_access@example.com', is_active=True,
        )
        UserRole.objects.create(user=self.ops, role=Role.OPS.value)
        self.plain = User.objects.create_user(
            username='ops_access_plain', password='Str0ng!pass123',
            email='ops_plain@example.com', is_active=True,
        )
        self.client = APIClient()

    def test_admin_panel_roles_include_ops(self):
        """准入名单必须含 ops（单一真源 ADMIN_PANEL_ROLES）。"""
        self.assertIn(Role.OPS.value, ADMIN_PANEL_ROLES)
        self.assertNotIn(Role.CUSTOMER.value, ADMIN_PANEL_ROLES)

    def test_has_any_role_matches_ops(self):
        self.assertTrue(has_any_role(self.ops, ADMIN_PANEL_ROLES))
        self.assertFalse(has_any_role(self.plain, ADMIN_PANEL_ROLES))

    def test_ops_can_login_admin_panel(self):
        """运维账号走后台登录接口 → 200（此前被 401 挡在门外）。"""
        payload = {
            'email': 'ops_access@example.com',
            'username': 'ops_access_ops',
            'password': 'Str0ng!pass123',
            'verify_id': 'verify-ops-1',
            'code': '123456',
            'turnstile_token': 'stub-token',
        }
        with mock.patch(
            'apps.users.views.EmailVerifyService.get_verify_email',
            return_value='ops_access@example.com',
        ), mock.patch(
            'apps.users.views.EmailVerifyService.verify_code', return_value=True
        ), mock.patch(
            'apps.users.views.verify_turnstile', return_value=True
        ):
            res = self.client.post(
                '/api/v1/users/login/', payload, format='json',
            )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue((res.json().get('data') or {}).get('authenticated'))

    def test_plain_user_cannot_login_admin_panel(self):
        """普通用户没有后台角色 → 401。"""
        payload = {
            'email': 'ops_plain@example.com',
            'username': 'ops_access_plain',
            'password': 'Str0ng!pass123',
            'verify_id': 'verify-plain-1',
            'code': '123456',
            'turnstile_token': 'stub-token',
        }
        with mock.patch(
            'apps.users.views.EmailVerifyService.get_verify_email',
            return_value='ops_plain@example.com',
        ), mock.patch(
            'apps.users.views.EmailVerifyService.verify_code', return_value=True
        ), mock.patch(
            'apps.users.views.verify_turnstile', return_value=True
        ):
            res = self.client.post(
                '/api/v1/users/login/', payload, format='json',
            )
        self.assertEqual(res.status_code, 401, res.content)


class ReadonlyRoleInvariantTests(TestCase):
    """B. 只读角色的权限点约束（写入侧拦截 + 判定侧过滤）。"""

    def setUp(self):
        self.superu = User.objects.create_user(
            username='ro_super', password='Str0ng!pass123',
            is_active=True, is_staff=True, is_superuser=True,
        )
        self.ops = User.objects.create_user(
            username='ro_ops', password='Str0ng!pass123', is_active=True,
        )
        UserRole.objects.create(user=self.ops, role=Role.OPS.value)
        self.client = APIClient()

    def test_readonly_roles_registry(self):
        self.assertTrue(is_readonly_role(Role.OPS.value))
        self.assertFalse(is_readonly_role(Role.SUPERADMIN.value))
        self.assertFalse(is_readonly_role(Role.ADMIN_LEADER.value))

    def test_matrix_write_rejects_write_perm_for_ops(self):
        """给 ops 授权写权限点 → 400，且不落库。"""
        self.client.force_authenticate(user=self.superu)
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.OPS.value, 'perm_codes': ['goods.spu.read', 'goods.spu.write']},
            format='json',
        )
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('goods.spu.write', res.json().get('detail', ''))
        self.assertFalse(
            RolePermission.objects.filter(
                role=Role.OPS.value, perm_code='goods.spu.write',
            ).exists()
        )

    def test_matrix_write_accepts_read_perm_for_ops(self):
        """给 ops 授权只读权限点 → 200（运维仍可调整可见范围）。"""
        self.client.force_authenticate(user=self.superu)
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.OPS.value, 'perm_codes': ['goods.spu.read', 'order.read']},
            format='json',
        )
        self.assertEqual(res.status_code, 200, res.content)

    def test_dirty_db_grant_does_not_leak_to_ops(self):
        """DB 里被写脏（ops 多了写权限点）→ 判定侧过滤，不生效。"""
        RolePermission.objects.create(
            role=Role.OPS.value, perm_code='goods.spu.write',
            granted_by=self.superu,
        )
        RolePermission.objects.create(
            role=Role.OPS.value, perm_code='order.read',
            granted_by=self.superu,
        )
        from apps.rbac.services import invalidate_all
        invalidate_all()

        perms = get_user_perms(self.ops)
        self.assertNotIn('goods.spu.write', perms)
        self.assertFalse(has_perm(self.ops, 'goods.spu.write'))
        self.assertIn('order.read', perms)

    def test_read_perm_codes_are_all_read_suffixed(self):
        """只读权限点集合必须全部是 *.read。"""
        for code in READ_PERM_CODES:
            self.assertTrue(code.endswith('.read'), code)


class OpsWriteOperationsRejectedTests(TestCase):
    """C. ops 的写操作一律 403，只读操作 200。"""

    def setUp(self):
        self.ops = User.objects.create_user(
            username='ops_write_ops', password='Str0ng!pass123', is_active=True,
        )
        UserRole.objects.create(user=self.ops, role=Role.OPS.value)
        # 给 ops 落一份只读授权（与生产默认矩阵一致）
        for code in ('goods.spu.read', 'order.read', 'rbac.matrix.read',
                     'rbac.user.read', 'users.email_template.read'):
            RolePermission.objects.create(
                role=Role.OPS.value, perm_code=code, granted_by=self.ops,
            )
        from apps.rbac.services import invalidate_all
        invalidate_all()

        self.client = APIClient()
        self.client.force_authenticate(user=self.ops)

    def test_read_operations_allowed(self):
        """只读接口 → 200。"""
        self.assertEqual(self.client.get('/api/v1/rbac/matrix').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/rbac/users').status_code, 200)
        me = self.client.get('/api/v1/rbac/me')
        self.assertEqual(me.status_code, 200)
        payload = me.json()
        self.assertIn('is_ops', payload)
        self.assertTrue(payload['is_ops'])

    def test_rbac_me_exposes_only_read_perms(self):
        """/rbac/me 返回的权限点里不得含任何写权限码。"""
        me = self.client.get('/api/v1/rbac/me').json()
        for code in me['permissions']:
            self.assertTrue(code.endswith('.read'), code)

    def test_matrix_write_forbidden(self):
        res = self.client.put(
            '/api/v1/rbac/matrix',
            {'role': Role.OPS.value, 'perm_codes': ['goods.spu.read']},
            format='json',
        )
        self.assertEqual(res.status_code, 403)

    def test_user_role_assign_forbidden(self):
        res = self.client.put(
            f'/api/v1/rbac/users/{self.ops.id}/roles',
            {'roles': [Role.OPS.value]},
            format='json',
        )
        self.assertEqual(res.status_code, 403)

    def test_email_template_write_forbidden(self):
        res = self.client.put(
            '/api/v1/users/email/templates/verify_code/',
            {'subject': 'x', 'html_body': '<p>x</p>', 'text_body': 'x',
             'is_active': True},
            format='json',
        )
        self.assertEqual(res.status_code, 403)

    def test_order_ship_forbidden(self):
        res = self.client.post(
            '/api/v1/order/admin/NO-SUCH-ORDER/ship/',
            {'tracking_no': 'SF123'},
            format='json',
        )
        # 守卫先于业务判定 → 403（不是 404）
        self.assertEqual(res.status_code, 403)

    def test_order_cancel_forbidden(self):
        res = self.client.post(
            '/api/v1/order/admin/NO-SUCH-ORDER/cancel/',
            {'reason': 'test'},
            format='json',
        )
        self.assertEqual(res.status_code, 403)


class OpsCustomerServiceReadonlyTests(TestCase):
    """客服域：ops 只能看，不能发消息 / 关闭会话。"""

    def setUp(self):
        self.ops = User.objects.create_user(
            username='ops_cs_ops', password='Str0ng!pass123', is_active=True,
        )
        UserRole.objects.create(user=self.ops, role=Role.OPS.value)
        RolePermission.objects.create(
            role=Role.OPS.value, perm_code='cs.conversation.read',
            granted_by=self.ops,
        )
        from apps.rbac.services import invalidate_all
        invalidate_all()
        self.client = APIClient()
        self.client.force_authenticate(user=self.ops)

    def test_can_reply_is_false_for_ops(self):
        """_cs_can_reply 对 ops 必须为 False（前端据此禁用输入框）。"""
        from apps.customer_service.serializers import _cs_can_reply
        from apps.customer_service.models import Conversation
        from django.contrib.auth.models import User as DjangoUser

        customer = DjangoUser.objects.create_user(
            username='ops_cs_customer', password='Str0ng!pass123', is_active=True,
        )
        conv = Conversation.objects.create(
            user=customer, status='open',
        )
        self.assertFalse(_cs_can_reply(conv, self.ops))

    def test_message_post_forbidden(self):
        res = self.client.post(
            '/api/v1/chat/conversations/999999/messages/',
            {'content': 'hello', 'type': 'text'},
            format='json',
        )
        self.assertEqual(res.status_code, 403)
