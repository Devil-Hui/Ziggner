"""支付/退款 API 契约回归 —— 前后端字段集、状态机单一事实来源。

运行：pytest backend/tests/test_payment_contract.py -v
"""
import pytest
from django.test import SimpleTestCase

from apps.payment.serializers import RefundStatusSerializer
from apps.payment.models import PaymentMethod, PaymentStatus
from apps.order.models import OrderStatus

pytestmark = pytest.mark.unit


class RefundContractTests(SimpleTestCase):
    """退款列表契约：前端按字段名消费，后端不得漂移。"""

    EXPECTED_FIELDS = {
        'refund_no', 'order_no', 'payment_no', 'amount', 'reason', 'status',
        'status_display', 'gateway_refund_id', 'created_at', 'updated_at',
    }

    def test_refund_status_serializer_fields_match_frontend_contract(self):
        self.assertEqual(set(RefundStatusSerializer().fields.keys()), self.EXPECTED_FIELDS)

    def test_legacy_phantom_fields_are_absent(self):
        """旧前端用 id / payment.order_no 过滤 → 列表恒空；这些字段不得回归。"""
        fields = set(RefundStatusSerializer().fields.keys())
        self.assertNotIn('id', fields)
        self.assertNotIn('payment', fields)

    def test_order_no_is_real_field_not_nested(self):
        field = RefundStatusSerializer().fields['order_no']
        self.assertEqual(field.source, 'payment.order.order_no')


class PaymentEnumContractTests(SimpleTestCase):
    """支付方式与状态枚举：单一事实来源，禁止静默漂移。"""

    def test_payment_methods_are_exactly_paypal_stripe_creem(self):
        self.assertEqual(set(PaymentMethod.values), {'paypal', 'stripe', 'creem'})

    def test_payment_status_has_cancelled_for_expired_pending(self):
        # 超时流水与用户取消共用 CANCELLED，不再引入第四种「超时」状态
        self.assertIn('cancelled', PaymentStatus.values)

    def test_order_status_is_single_source(self):
        self.assertEqual(
            set(OrderStatus.values),
            {'pending_payment', 'paid', 'shipped', 'delivered', 'completed', 'cancelled'},
        )


class DeadEntryGuardTests(SimpleTestCase):
    def test_mock_simulator_endpoint_is_removed(self):
        from apps.payment.urls import urlpatterns
        paths = [str(p.pattern) for p in urlpatterns]
        self.assertFalse(any('mock' in p for p in paths), paths)
