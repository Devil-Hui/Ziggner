"""管理端 SPU 列表回归测试。

PR1 根因：`admin_spu.py` 在视图函数内部误用 `from .models import ProductMedia`，
请求 `/api/v1/goods/spu/admin` 时触发 `ModuleNotFoundError: apps.goods.views.models`。
"""
import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.goods.models import Brand, Category, ProductMedia, SKU, SPU, SPUStatus

pytestmark = pytest.mark.integration

ADMIN_SPU_LIST_URL = '/api/v1/goods/spu/admin'


class AdminSPUListRegressionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = get_user_model().objects.create_superuser(
            username='admin_spu_regression',
            email='admin_spu_regression@example.com',
            password='regression-password',
        )
        self.client.force_authenticate(self.admin)

    def test_list_returns_ok_with_product_media(self):
        brand = Brand.objects.create(name='Regression Brand')
        category = Category.objects.create(name='Regression Category')
        spu = SPU.objects.create(
            name='Regression SPU',
            brand=brand,
            category=category,
            status=SPUStatus.ON_SALE,
        )
        ProductMedia.objects.create(
            spu=spu,
            media_type=ProductMedia.MediaType.IMAGE,
            status=ProductMedia.MediaStatus.ACTIVE,
            sort_order=0,
            list_url='/media/regression-list.webp',
        )

        response = self.client.get(ADMIN_SPU_LIST_URL, {'page': 1, 'page_size': 20})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total'], 1)
        item = response.data['items'][0]
        self.assertEqual(item['id'], spu.id)
        self.assertEqual(item['main_image_thumb'], '/media/regression-list.webp')

    def test_list_returns_ok_without_rows(self):
        response = self.client.get(ADMIN_SPU_LIST_URL, {'page': 1, 'page_size': 20})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total'], 0)
        self.assertEqual(response.data['items'], [])

    def _seed_rows(self, count=5):
        brand = Brand.objects.create(name='Perf Brand')
        category = Category.objects.create(name='Perf Category')
        return [
            SPU.objects.create(
                name=f'Perf SPU {i:03d}',
                brand=brand,
                category=category,
                status=SPUStatus.ON_SALE,
            )
            for i in range(count)
        ]

    def test_page_size_is_capped(self):
        self._seed_rows(3)
        response = self.client.get(ADMIN_SPU_LIST_URL, {'page': 1, 'page_size': 10000})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['page_size'], 100)
        self.assertEqual(len(response.data['items']), 3)

    def test_cursor_pagination_keeps_filter_sort_and_order(self):
        rows = self._seed_rows(5)
        response = self.client.get(ADMIN_SPU_LIST_URL, {
            'cursor': rows[-1].id, 'page_size': 2, 'sort': 'id', 'order': 'desc',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.data['items']], [rows[3].id, rows[2].id])
        self.assertTrue(response.data['has_more'])
        self.assertIsNotNone(response.data['next_cursor'])

    def test_server_side_sort(self):
        rows = self._seed_rows(3)
        response = self.client.get(ADMIN_SPU_LIST_URL, {
            'page': 1, 'page_size': 10, 'sort': 'name', 'order': 'asc',
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.data['items']], [r.id for r in rows])

    def test_q_matches_name_and_sku_code(self):
        rows = self._seed_rows(2)
        SKU.objects.create(spu=rows[0], sku_code='UNIQUE-SKU-1', price='10.00')
        response = self.client.get(ADMIN_SPU_LIST_URL, {'q': 'UNIQUE-SKU-1'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['id'] for item in response.data['items']], [rows[0].id])
