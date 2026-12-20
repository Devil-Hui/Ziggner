from decimal import Decimal

from rest_framework import serializers
from .models import PaymentLog, PaymentMethod, RefundLog
from utils.url_security import is_safe_redirect


class CreatePaymentSerializer(serializers.Serializer):
    order_no = serializers.CharField(max_length=32)
    method = serializers.ChoiceField(choices=PaymentMethod.choices)
    success_url = serializers.CharField(max_length=500, required=False, default='')
    cancel_url = serializers.CharField(max_length=500, required=False, default='')

    def validate_success_url(self, value):
        if value and not is_safe_redirect(value):
            raise serializers.ValidationError('unsupported redirect url')
        return value

    def validate_cancel_url(self, value):
        if value and not is_safe_redirect(value):
            raise serializers.ValidationError('unsupported redirect url')
        return value


class MockPaymentScenarioSerializer(serializers.Serializer):
    scenario = serializers.ChoiceField(choices=('success', 'failure', 'cancel', 'timeout'))


class CreateRefundSerializer(serializers.Serializer):
    order_no = serializers.CharField(max_length=32)
    reason = serializers.CharField(max_length=500, required=False, default='')
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'),
                                       required=False, default=None,
                                       help_text='退款金额，不传则全额退款')
    idempotency_key = serializers.RegexField(
        r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$',
        trim_whitespace=False,
        help_text='客户端退款幂等键；优先使用 Idempotency-Key 请求头。',
    )


class RefundStatusSerializer(serializers.ModelSerializer):
    """退款状态查询序列化器（唯一契约：前端按本字段集消费）"""
    refund_no = serializers.CharField(read_only=True)
    order_no = serializers.CharField(source='payment.order.order_no', read_only=True)
    payment_no = serializers.CharField(source='payment.payment_no', read_only=True)
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    reason = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    status_display = serializers.SerializerMethodField()
    gateway_refund_id = serializers.CharField(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    def get_status_display(self, obj):
        status_map = {
            'pending': '待处理',
            'succeeded': '退款成功',
            'failed': '退款失败',
            'unknown': '结果确认中',
        }
        return status_map.get(obj.status, obj.status)

    class Meta:
        model = RefundLog
        fields = ['refund_no', 'order_no', 'payment_no', 'amount', 'reason', 'status',
                  'status_display', 'gateway_refund_id', 'created_at', 'updated_at']


class PaymentStatusSerializer(serializers.Serializer):
    paid = serializers.BooleanField()
    status = serializers.CharField(allow_null=True)
    method = serializers.CharField()
    payment_no = serializers.CharField()
    amount = serializers.FloatField()


class PaymentLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentLog
        fields = ['id', 'payment_no', 'amount', 'method', 'status', 'remark', 'created_at']
