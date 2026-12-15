from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.cart.models import Cart, CartItem
from apps.goods.models import Brand, Category, SKU, SPU, SPUStatus
from apps.order.models import AfterSaleType, Order, OrderStatus
from apps.order.services import OrderService
from apps.promotion.models import Coupon, DiscountType, UserCoupon
from apps.promotion.services import PromotionService

pytestmark = pytest.mark.integration


class CheckoutFixture(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username=f'checkout-{self._testMethodName}', password='pw',
        )
        self.cart = Cart.objects.create(user=self.user)
        self.brand = Brand.objects.create(name='brand')
        self.category = Category.objects.create(name='category')
        self.spu = SPU.objects.create(
            name='spu',
            brand=self.brand,
            category=self.category,
            status=SPUStatus.ON_SALE,
            product_kind='physical',
        )
        self.sku = SKU.objects.create(
            spu=self.spu,
            sku_code='SKU-CORE',
            price=Decimal('10.00'),
            stock=10,
        )
        self.item = CartItem.objects.create(
            cart=self.cart, sku=self.sku, quantity=2, selected=True,
        )

    def checkout(self, **kwargs):
        return OrderService.checkout(
            self.user,
            [self.item.pk],
            'Buyer',
            '13800000000',
            {'city': 'Shenzhen', 'address': 'test'},
            **kwargs,
        )


class CheckoutTests(CheckoutFixture):
    def test_checkout_creates_order_and_deducts_stock(self):
        order = self.checkout(idempotency_key='idem-1')
        self.assertEqual(order.total_amount, Decimal('20.00'))
        self.assertEqual(order.actual_amount, Decimal('20.00'))
        self.assertEqual(order.status, OrderStatus.PENDING_PAYMENT)
        self.assertEqual(order.items.count(), 1)
        self.sku.refresh_from_db()
        self.assertEqual(self.sku.stock, 8)
        self.assertFalse(CartItem.objects.filter(pk=self.item.pk).exists())

        again = self.checkout(idempotency_key='idem-1')
        self.assertEqual(again.pk, order.pk)
        self.assertEqual(Order.objects.filter(user=self.user).count(), 1)

    def test_checkout_rejects_empty_and_unavailable_items(self):
        with self.assertRaisesMessage(ValueError, 'NO_ITEMS_SELECTED'):
            OrderService.checkout(self.user, [], 'Buyer', '13800000000', {})

        self.item.quantity = 99
        self.item.save(update_fields=['quantity'])
        with self.assertRaisesMessage(ValueError, 'INSUFFICIENT_STOCK'):
            self.checkout(idempotency_key='idem-stock')

        self.item.quantity = 1
        self.item.save(update_fields=['quantity'])
        self.spu.status = SPUStatus.DRAFT
        self.spu.save(update_fields=['status'])
        with self.assertRaisesMessage(ValueError, 'SKU_NOT_AVAILABLE'):
            self.checkout(idempotency_key='idem-draft')

    def test_checkout_with_coupon(self):
        now = timezone.now()
        coupon = Coupon.objects.create(
            code='COREFIX',
            name='core fixed',
            discount_type=DiscountType.FIXED,
            amount=Decimal('3.00'),
            min_amount=Decimal('0'),
            total_count=10,
            start_time=now - timezone.timedelta(hours=1),
            end_time=now + timezone.timedelta(hours=1),
        )
        user_coupon = UserCoupon.objects.create(user=self.user, coupon=coupon)
        order = self.checkout(user_coupon_id=user_coupon.pk, idempotency_key='idem-coupon')
        self.assertEqual(order.discount_amount, Decimal('3.00'))
        self.assertEqual(order.actual_amount, Decimal('17.00'))
        self.assertEqual(order.coupon_snapshot['code'], 'COREFIX')
        user_coupon.refresh_from_db()
        self.assertEqual(user_coupon.status, UserCoupon.Status.LOCKED)

    def test_prepare_discount_rejects_invalid_coupon(self):
        with self.assertRaisesMessage(ValueError, 'COUPON_INVALID'):
            PromotionService.prepare_discount(self.user, user_coupon_id=999999)
        self.assertEqual(
            PromotionService.prepare_discount(self.user),
            (None, Decimal('0.00')),
        )


class OrderServiceTests(CheckoutFixture):
    def test_query_cancel_and_deliver(self):
        order = self.checkout()
        results, total = OrderService.get_order_list(self.user)
        self.assertEqual(total, 1)
        self.assertEqual(results[0]['order_no'], order.order_no)
        self.assertEqual(OrderService.get_order_detail(self.user, order.order_no).pk, order.pk)

        OrderService.cancel_order(self.user, order.order_no, reason='changed mind')
        order.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.CANCELLED)
        self.assertEqual(order.cancel_reason, 'changed mind')
        self.sku.refresh_from_db()
        self.assertEqual(self.sku.stock, 10)

        with self.assertRaisesMessage(ValueError, 'ORDER_NOT_FOUND'):
            OrderService.cancel_order(self.user, 'NO-SUCH-ORDER')
        with self.assertRaisesMessage(ValueError, 'ORDER_NOT_FOUND'):
            OrderService.confirm_delivered(self.user, 'NO-SUCH-ORDER')

        order.status = OrderStatus.SHIPPED
        order.save(update_fields=['status'])
        OrderService.confirm_delivered(self.user, order.order_no)
        order.refresh_from_db()
        self.assertEqual(order.status, OrderStatus.DELIVERED)

    def test_after_sale_guards_and_creation(self):
        order = self.checkout()
        with self.assertRaisesMessage(ValueError, 'ORDER_CANNOT_AFTER_SALE'):
            OrderService.apply_after_sale(self.user, order.order_no, AfterSaleType.RETURN, 'no', Decimal('1'))
        with self.assertRaisesMessage(ValueError, 'AFTER_SALE_AMOUNT_EXCEEDED'):
            order.status = OrderStatus.DELIVERED
            order.save(update_fields=['status'])
            OrderService.apply_after_sale(self.user, order.order_no, AfterSaleType.RETURN, 'too much', Decimal('99'))
        with self.assertRaisesMessage(ValueError, 'ORDER_NOT_FOUND'):
            OrderService.apply_after_sale(self.user, 'NO-SUCH', AfterSaleType.RETURN, 'no', Decimal('1'))

        after_sale = OrderService.apply_after_sale(
            self.user, order.order_no, AfterSaleType.RETURN, 'defect', Decimal('5'),
        )
        self.assertEqual(after_sale.amount, Decimal('5'))
        self.assertEqual(OrderService.get_after_sale(self.user, order.order_no).pk, after_sale.pk)
        with self.assertRaisesMessage(ValueError, 'ORDER_NOT_FOUND'):
            OrderService.get_after_sale(self.user, 'NO-SUCH')

        after_sale.approve('ok')
        after_sale.complete_refund()
        after_sale.refresh_from_db()
        self.assertEqual(after_sale.status, 'completed')
        with self.assertRaises(ValueError):
            after_sale.approve('again')


class PromotionFlowTests(CheckoutFixture):
    def test_coupon_audience_and_scope_validation(self):
        now = timezone.now()
        coupon = Coupon.objects.create(
            code='SCOPE',
            name='scope',
            discount_type=DiscountType.PERCENT,
            amount=Decimal('10'),
            min_amount=Decimal('5'),
            total_count=3,
            start_time=now - timezone.timedelta(minutes=5),
            end_time=now + timezone.timedelta(minutes=5),
        )
        coupon.scopes.create(scope_type='spu', target_id=self.spu.pk)
        user_coupon = UserCoupon.objects.create(user=self.user, coupon=coupon)
        items = [{
            'sku': self.sku,
            'subtotal': Decimal('20'),
            'has_activity': False,
        }]
        applied, discount = PromotionService.prepare_discount(self.user, user_coupon_id=user_coupon.pk, items=items)
        self.assertEqual(applied.pk, user_coupon.pk)
        self.assertEqual(discount, Decimal('2.00'))

        with self.assertRaisesMessage(ValueError, 'COUPON_NOT_APPLICABLE'):
            PromotionService.prepare_discount(
                self.user,
                user_coupon_id=user_coupon.pk,
                items=[{'sku': self.sku, 'subtotal': Decimal('0'), 'has_activity': False}],
            )

        coupon.stackable = False
        coupon.save(update_fields=['stackable'])
        with self.assertRaisesMessage(ValueError, 'COUPON_NOT_STACKABLE'):
            PromotionService.prepare_discount(
                self.user,
                user_coupon_id=user_coupon.pk,
                items=[{'sku': self.sku, 'subtotal': Decimal('20'), 'has_activity': True}],
            )

    def test_coupon_claim_and_release(self):
        now = timezone.now()
        coupon = Coupon.objects.create(
            code='CLAIM',
            name='claim',
            discount_type=DiscountType.FIXED,
            amount=Decimal('2'),
            min_amount=Decimal('0'),
            total_count=3,
            per_user_limit=2,
            start_time=now - timezone.timedelta(minutes=5),
            end_time=now + timezone.timedelta(minutes=5),
        )
        PromotionService.claim(self.user, coupon.code)
        self.assertTrue(UserCoupon.objects.filter(user=self.user, coupon=coupon).exists())
        PromotionService.release_expired_locks()
        coupon.refresh_from_db()
        self.assertGreaterEqual(coupon.claimed_count, 1)
