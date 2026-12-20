"""Webhook 事件分支回归 —— timeout/dispute/未知事件不得静默卡死在待支付。

运行：pytest backend/tests/test_webhook_states.py -v
"""
import hashlib
import hmac
import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.order.models import Order
from apps.payment.models import PaymentLog, PaymentStatus

pytestmark = pytest.mark.integration

User = get_user_model()
MOCK_SECRET = 'webhook-state-secret'
WEBHOOK_URL = '/api/v1/payment/webhook/mock/'


def _post(client, payment, scenario, event_id):
    payload = {
        'gateway_payment_id': payment.gateway_payment_id,
        'event_id': event_id,
        'scenario': scenario,
        'amount': str(payment.amount),
        'currency': payment.currency,
    }
    raw = json.dumps(payload, separators=(',', ':'))
    sig = hmac.new(MOCK_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return client.post(WEBHOOK_URL, data=raw, content_type='application/json',
                       HTTP_X_SIGNATURE=sig)


@override_settings(ENABLE_MOCK_PAYMENT=True, MOCK_PAYMENT_SECRET=MOCK_SECRET)
class WebhookBranchTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='webhook-buyer', password='Passw0rd!123')
        self.order = Order.objects.create(
            user=self.user, total_amount=Decimal('10.00'), actual_amount=Decimal('10.00'),
            shipping_name='B', shipping_phone='13800000000',
        )
        self.payment = PaymentLog.objects.create(
            user=self.user, order=self.order, amount=Decimal('10.00'), currency='USD',
            method='mock', status=PaymentStatus.PENDING, gateway_payment_id='pay_hook_1',
        )

    def test_timeout_event_cancels_payment(self):
        """timeout 有明确转移 CANCELLED，不再落 else 卡在 PENDING。"""
        res = _post(self.client, self.payment, 'timeout', 'evt-timeout-1')
        self.assertEqual(res.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.CANCELLED)

    def test_unknown_event_is_observable_not_silent(self):
        """白名单外事件被显式标注 ignored_event，而不是无痕存档。"""
        res = _post(self.client, self.payment, 'mystery_event', 'evt-unknown-1')
        self.assertEqual(res.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.PENDING)
        self.assertEqual(self.payment.gateway_data.get('ignored_event'), 'mystery_event')

    def test_dispute_event_does_not_reverse_payment(self):
        """已成功支付收到争议通知：早退 already_processed，不反转状态。"""
        self.payment.status = PaymentStatus.SUCCESS
        self.payment.save(update_fields=['status'])
        res = _post(self.client, self.payment, 'dispute', 'evt-dispute-1')
        self.assertEqual(res.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.SUCCESS)
        self.assertNotEqual(self.payment.status, PaymentStatus.FAILED)

    def test_dispute_scenario_on_pending_is_observable(self):
        """待支付收到争议类通知：落 ignored_event 标记，不误判为失败/成功。"""
        res = _post(self.client, self.payment, 'dispute', 'evt-dispute-2')
        self.assertEqual(res.status_code, 200)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.PENDING)
        self.assertEqual(self.payment.gateway_data.get('ignored_event'), 'dispute')

    def test_dispute_created_mapped_event_is_observable(self):
        """真实网关 dispute_created 事件落 dispute 标记，不反转状态。"""
        from apps.payment.services import PaymentService
        self.assertEqual(
            PaymentService._extract_event('stripe', {'type': 'charge.dispute.created'}),
            'dispute_created',
        )
        self.assertEqual(
            PaymentService._extract_event('paypal', {'event_type': 'CUSTOMER.DISPUTE.CREATED'}),
            'dispute_created',
        )


class TimeoutConfigTests(TestCase):
    def test_order_and_payment_timeout_share_single_source(self):
        from django.conf import settings
        self.assertEqual(
            settings.ORDER_AUTO_SETTINGS['CANCEL_UNPAID_MINUTES'],
            settings.PAYMENT_PENDING_TTL_MINUTES,
        )
        self.assertEqual(
            settings.PAYMENT_MAX_PENDING_MINUTES,
            settings.PAYMENT_PENDING_TTL_MINUTES,
        )
