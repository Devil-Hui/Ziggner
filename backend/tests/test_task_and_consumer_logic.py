import os
import tempfile
from http.cookies import SimpleCookie
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from asgiref.sync import async_to_sync
from django.test import SimpleTestCase
from PIL import Image

from apps.customer_service.consumers import ACCESS_COOKIE, CustomerServiceConsumer
from apps.goods import tasks as goods_tasks
from apps.goods.models import SPUStatus
from apps.goods.services import SPUStatusCache
from apps.users.session_auth import ACCESS_COOKIE as SESSION_ACCESS_COOKIE

pytestmark = [pytest.mark.unit, pytest.mark.integration]


class GoodsTaskTests(SimpleTestCase):
    def test_image_and_csv_tasks(self):
        task = goods_tasks.ProcessProductImageTask()
        self.assertEqual(
            task.exec(SimpleNamespace(), '/missing/image.png'),
            {'status': 'skipped', 'path': '/missing/image.png'},
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'source.png')
            Image.new('RGB', (4, 4)).save(path)
            result = task.exec(SimpleNamespace(), path, sizes=[(2, 2)])
            self.assertEqual(result['status'], 'done')
            self.assertEqual(len(result['thumbnails']), 1)
            self.assertTrue(os.path.exists(result['thumbnails'][0]))

            csv_path = os.path.join(directory, 'items.csv')
            with open(csv_path, 'w', encoding='utf-8') as stream:
                stream.write('name\nwidget\n')
            self.assertEqual(
                goods_tasks.BatchImportProductsTask().exec(SimpleNamespace(), csv_path),
                {'success': 1, 'failed': 0},
            )
        with self.assertRaisesMessage(ValueError, '仅支持 CSV 格式'):
            goods_tasks.BatchImportProductsTask().exec(SimpleNamespace(), 'items.xlsx')

    def test_ranking_scheduled_and_cache_tasks(self):
        with patch('apps.goods.models.SKU.objects.filter') as filtered, \
                patch('django.core.cache.cache.set') as cache_set:
            filtered.return_value.order_by.return_value.values.return_value.__getitem__.return_value = [
                {'id': 1, 'sales': 9},
            ]
            result = goods_tasks.RecalcSalesRankingTask().exec(SimpleNamespace())
            self.assertEqual(result, {'count': 1})
            cache_set.assert_called_once_with('goods:ranking:sales', [{'id': 1, 'sales': 9}], timeout=7200)

        to_publish = SimpleNamespace(id=1, status=SPUStatus.APPROVED, put_on_sale=MagicMock())
        to_unpublish = SimpleNamespace(id=2, status=SPUStatus.ON_SALE, put_off_sale=MagicMock())
        with patch('apps.goods.models.SPU.objects.filter', side_effect=[[to_publish], [to_unpublish]]), \
                patch.object(SPUStatusCache, 'set') as status_set:
            result = goods_tasks.ExecuteScheduledPublishTask().exec(SimpleNamespace())
            self.assertEqual(result, {'published': 1, 'unpublished': 1})
            to_publish.put_on_sale.assert_called_once()
            to_unpublish.put_off_sale.assert_called_once()
            self.assertEqual(status_set.call_count, 2)

        with patch('apps.goods.services.GoodsCacheService.warm_hot_products') as warm_hot, \
                patch('apps.goods.services.GoodsCacheService.warm_category_tree') as warm_category, \
                patch('apps.goods.services.GoodsCacheService.warm_bloom_filters') as warm_bloom:
            goods_tasks.warm_hot_product_cache()
            goods_tasks.warm_category_cache()
            goods_tasks.warm_bloom_filter_task()
            warm_hot.assert_called_once()
            warm_category.assert_called_once()
            warm_bloom.assert_called_once()

        with patch('apps.goods.media_service.MediaService.clean_expired', return_value=3):
            self.assertEqual(
                goods_tasks.CleanExpiredMediaTask().exec(SimpleNamespace()),
                {'cleaned': 3},
            )

    def test_media_upload_task_paths(self):
        task = goods_tasks.UploadMediaToCloudTask()
        with patch('apps.goods.models.ProductMedia.objects.get') as media_get, \
                patch('apps.goods.media_service.MediaService.get_media_from_redis') as get_media, \
                patch('utils.storage.get_storage') as get_storage:
            media_get.return_value = SimpleNamespace(redis_key='')
            result = task.exec(SimpleNamespace(), [1])
            self.assertEqual(result['failed'], 1)
            self.assertEqual(result['details'][0]['error'], 'no redis_key')

            media_get.return_value = SimpleNamespace(redis_key='k', media_type='image', spu_id=2)
            get_media.return_value = {}
            result = task.exec(SimpleNamespace(), [2])
            self.assertEqual(result['details'][0]['error'], 'redis data not found')

            media = SimpleNamespace(
                redis_key='k3',
                media_type='image',
                spu_id=3,
                thumb_url='', list_url='', large_url='', original_url='',
                video_url='', video_thumb_url='', video_list_url='', video_large_url='',
                status='pending',
                save=MagicMock(),
            )
            media_get.return_value = media
            get_media.return_value = {'thumb': 'aGVsbG8='}
            get_storage.return_value.upload.return_value = {'url': 'https://cdn/thumb.jpg'}
            with patch('apps.goods.models.ProductMedia.objects.filter') as media_filter, \
                    patch('apps.goods.media_service.MediaService.delete_media_from_redis') as delete_media, \
                    patch('apps.goods.media_service.MediaService.sync_main_image') as sync_main:
                media_filter.return_value.first.return_value = media
                result = task.exec(SimpleNamespace(), [3])
            self.assertEqual(result['success'], 1)
            self.assertEqual(media.thumb_url, 'https://cdn/thumb.jpg')
            self.assertEqual(media.status, 'active')
            delete_media.assert_called_once()
            sync_main.assert_called_once_with(3)
            task.on_failure(SimpleNamespace(), ValueError('boom'))

    def test_database_backup_task(self):
        task = goods_tasks.DatabaseBackupTask()
        completed = MagicMock()
        completed.__enter__.return_value = completed
        with patch('gzip.open', return_value=completed), \
                patch('subprocess.run', return_value=SimpleNamespace(returncode=0, stderr=b'')), \
                patch('os.makedirs'), \
                patch('os.path.getsize', return_value=2048), \
                patch('os.listdir', return_value=[]):
            self.assertIsNone(task.run())

        with patch('gzip.open', return_value=completed), \
                patch('subprocess.run', return_value=SimpleNamespace(returncode=1, stderr=b'failed')), \
                patch('os.makedirs'):
            with self.assertRaisesMessage(RuntimeError, 'Backup failed'):
                task.run()

        with patch('gzip.open', return_value=completed), \
                patch('subprocess.run', return_value=SimpleNamespace(returncode=0, stderr=b'')), \
                patch('os.makedirs'), \
                patch('os.path.getsize', return_value=100):
            with self.assertRaisesMessage(RuntimeError, 'Backup too small'):
                task.run()


class ConsumerUtilityTests(SimpleTestCase):
    def test_token_helpers(self):
        consumer = CustomerServiceConsumer
        self.assertEqual(consumer._extract_token(''), '')
        self.assertEqual(consumer._extract_token('a=1&token=abc&b=2'), 'abc')
        self.assertEqual(consumer._extract_token('a=1'), '')

        scope = {'headers': [(b'authorization', b'Bearer abc')], 'query_string': b''}
        self.assertEqual(consumer._extract_auth_token(scope), 'abc')
        cookie = SimpleCookie()
        cookie[SESSION_ACCESS_COOKIE] = 'cookie-token'
        scope = {
            'headers': [(b'cookie', cookie.output(header='').strip().encode('latin-1'))],
            'query_string': b'',
        }
        self.assertEqual(consumer._extract_auth_token(scope), 'cookie-token')
        scope = {'headers': [(b'cookie', b'bad-cookie')], 'query_string': b'token=query-token'}
        self.assertEqual(consumer._extract_auth_token(scope), 'query-token')

    def test_card_refs(self):
        consumer = CustomerServiceConsumer
        self.assertEqual(consumer._strip_card_data_to_refs(None), {})
        self.assertEqual(
            consumer._strip_card_data_to_refs({'product_id': 1, 'order_no': 'N', 'sku_id': 2, 'name': 'x'}),
            {'spu_id': 1, 'order_no': 'N', 'sku_id': 2},
        )

    def test_rate_limit_and_flags(self):
        consumer = CustomerServiceConsumer.__new__(CustomerServiceConsumer)
        consumer.user = SimpleNamespace(id=7)
        with patch('utils.sliding_window.check_sliding_window', return_value=True) as limited:
            self.assertTrue(async_to_sync(consumer._check_rate_limit)())
            limited.assert_called_once()
        with patch('utils.sliding_window.check_sliding_window', side_effect=RuntimeError('down')):
            self.assertTrue(async_to_sync(consumer._check_rate_limit)())

        with patch('apps.customer_service.consumers.ConversationAccessPolicy.is_superadmin', return_value=True):
            self.assertTrue(consumer._is_superadmin_sync())

        consumer.is_admin = True
        consumer.conv_id = 'conv-1'
        with patch('apps.customer_service.models.Message.objects.filter') as filtered:
            async_to_sync(consumer._mark_messages_read)()
            filtered.assert_called_once_with(
                conversation_id='conv-1', sender_type='user', is_read=False,
            )
            filtered.return_value.update.assert_called_once_with(is_read=True)
