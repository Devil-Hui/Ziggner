"""支付状态机不变量回归 —— 已取消订单不得被标记为已支付/收款成功。

运行：pytest backend/tests/test_payment_state_invariants.py -v
"""
import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.order.models import Order, OrderStatus, PaymentStatus as OrderPaymentStatus
from apps.payment.models import PaymentLog, PaymentStatus, RefundLog, RefundStatus
from apps.payment.services import PaymentService

pytestmark = pytest.mark.integration

User = get_user_model()
MOCK_SECRET = 'invariant-mock-secret'
WEBHOOK_URL = '/api/v1/payment/webhook/mock/'


def _signed_body(payment, scenario='success'):
    payload = {
        'gateway_payment_id': payment.gateway_payment_id,
        'event_id': f'invariant:{payment.payment_no}:{scenario}',
        'scenario': scenario,
        'amount': str(payment.amount),
        'currency': payment.currency,
    }
    raw = json.dumps(payload, separators=(',', ':'))
    sig = hmac.new(MOCK_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return raw, sig


@override_settings(ENABLE_MOCK_PAYMENT=True, MOCK_PAYMENT_SECRET=MOCK_SECRET)
class CancelledOrderSettlementTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='late-buyer', password='Passw0rd!123')
        self.order = Order.objects.create(
            user=self.user, total_amount=Decimal('10.00'), actual_amount=Decimal('10.00'),
            shipping_name='Buyer', shipping_phone='13800000000',
        )
        self.payment = PaymentLog.objects.create(
            user=self.user, order=self.order, amount=Decimal('10.00'), currency='USD',
            method='mock', status=PaymentStatus.PENDING, gateway_payment_id='pay_late_1',
        )

    def _post_success(self):
        raw, sig = _signed_body(self.payment)
        return self.client.post(WEBHOOK_URL, data=raw, content_type='application/json',
                                HTTP_X_SIGNATURE=sig)

    def test_late_payment_on_cancelled_order_never_marks_paid(self):
        """订单已取消后到账：订单不进 PAID，支付不进 SUCCESS，落 REFUNDED 终态 + 自动退款。"""
        self.order.cancel(reason='user cancel')
        res = self._post_success()
        self.assertEqual(res.status_code, 200)

        self.order.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.CANCELLED)
        self.assertNotEqual(self.order.payment_status, OrderPaymentStatus.PAID)
        self.assertNotEqual(self.payment.status, PaymentStatus.SUCCESS)
        self.assertEqual(self.payment.status, PaymentStatus.REFUNDED)
        self.assertEqual(self.order.payment_status, OrderPaymentStatus.REFUNDED)
        self.assertTrue(RefundLog.objects.filter(
            payment=self.payment, idempotency_key=f'late-payment:{self.payment.payment_no}',
        ).exists())

    def test_late_payment_refund_is_idempotent(self):
        """重复回调不产生第二笔退款。"""
        self.order.cancel(reason='user cancel')
        self._post_success()
        raw, sig = _signed_body(self.payment)
        self.client.post(WEBHOOK_URL, data=raw, content_type='application/json',
                         HTTP_X_SIGNATURE=sig)
        self.assertEqual(RefundLog.objects.filter(payment=self.payment).count(), 1)

    def test_normal_payment_still_marks_order_paid(self):
        """正常路径不被破坏：待支付订单收款后进 PAID/SUCCESS。"""
        res = self._post_success()
        self.assertEqual(res.status_code, 200)
        self.order.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.PAID)
        self.assertEqual(self.order.payment_status, OrderPaymentStatus.PAID)
        self.assertEqual(self.payment.status, PaymentStatus.SUCCESS)

    def test_gateway_query_path_respects_cancelled_order(self):
        """主动查询补偿路径与 webhook 共用结算入口，不得绕过不变量。"""
        self.order.cancel(reason='user cancel')
        PaymentService._settle_received_payment(self.payment)
        self.order.refresh_from_db()
        self.payment.refresh_from_db()
        self.assertEqual(self.order.status, OrderStatus.CANCELLED)
        self.assertEqual(self.order.payment_status, OrderPaymentStatus.REFUNDED)
        self.assertEqual(self.payment.status, PaymentStatus.REFUNDED)


class OrderPayGuardTests(TestCase):
    def test_pay_refuses_cancelled_order(self):
        user = User.objects.create_user(username='guard-buyer', password='Passw0rd!123')
        order = Order.objects.create(
            user=user, total_amount=Decimal('1.00'), actual_amount=Decimal('1.00'),
            shipping_name='B', shipping_phone='13800000000',
        )
        order.cancel(reason='user cancel')
        with self.assertRaises(ValueError):
            order.pay(payment_method='mock')
