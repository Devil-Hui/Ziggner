from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from apps.cart.models import Cart, CartItem
from apps.goods.models import Brand, Category, SKU, SPU, SPUStatus
from apps.order.models import Order
from apps.order.services import OrderService

pytestmark = [pytest.mark.slow, pytest.mark.chaos]


class ConcurrentCheckoutTests(TransactionTestCase):
    def test_concurrent_checkout_never_oversells(self):
        User = get_user_model()
        brand = Brand.objects.create(name='chaos-brand')
        category = Category.objects.create(name='chaos-category')
        spu = SPU.objects.create(
            name='chaos-spu',
            brand=brand,
            category=category,
            status=SPUStatus.ON_SALE,
        )
        sku = SKU.objects.create(
            spu=spu,
            sku_code='CHAOS-SKU',
            price=Decimal('1.00'),
            stock=1,
        )

        users = []
        for index in range(2):
            user = User.objects.create_user(username=f'chaos-{index}', password='pw')
            cart = Cart.objects.create(user=user)
            CartItem.objects.create(cart=cart, sku=sku, quantity=1, selected=True)
            users.append(user)

        def checkout(user):
            item = CartItem.objects.get(cart__user=user)
            try:
                OrderService.checkout(
                    user, [item.pk], 'Buyer', '13800000000',
                    {'city': 'Shenzhen', 'address': 'chaos'},
                )
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(checkout, users))

        self.assertEqual(sum(results), 1)
        self.assertEqual(Order.objects.count(), 1)
        sku.refresh_from_db()
        self.assertEqual(sku.stock, 0)
