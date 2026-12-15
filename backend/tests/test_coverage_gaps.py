import io
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.conf import settings
from django.core.files.uploadedfile import InMemoryUploadedFile, SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image

from apps.goods.search_service import GoodsSearchService, _sanitize
from apps.payment.models import RefundStatus
from apps.payment.services import PaymentService
from utils import celery_task, upload_security
from utils.cache import NULL_PLACEHOLDER, Cache

pytestmark = [pytest.mark.unit, pytest.mark.integration]


def _image_upload(name='image.png', fmt='PNG'):
    buffer = io.BytesIO()
    Image.new('RGB', (1, 1)).save(buffer, format=fmt)
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


class UploadSecurityTests(SimpleTestCase):
    def test_filename_and_formula_helpers(self):
        self.assertEqual(upload_security._validate_plain_filename('a.PNG', ('.png',)), '.png')
        for bad in ('', 'a/../b.png', 'a\x00.png', 'a.exe'):
            with self.assertRaises(upload_security.UploadValidationError):
                upload_security._validate_plain_filename(bad, ('.png',))
        for value in ('=1', '+1', '-1', '@SUM(A1)', ' =1'):
            self.assertTrue(upload_security._is_formula(value))
        self.assertFalse(upload_security._is_formula(''))
        self.assertFalse(upload_security._is_formula('   '))
        self.assertEqual(upload_security.escape_csv_cell('=1'), "'=1")
        self.assertEqual(upload_security.escape_csv_cell('plain'), 'plain')
        self.assertEqual(upload_security.escape_csv_cell(None), '')

    def test_parse_csv_upload(self):
        upload = SimpleUploadedFile('items.csv', b'name,price\nwidget,1\n', content_type='text/csv')
        rows = upload_security.parse_csv_upload(upload)
        self.assertEqual(rows, [{'name': 'widget', 'price': '1'}])

        cases = [
            ('empty', SimpleUploadedFile('items.csv', b''), {}),
            ('oversize', SimpleUploadedFile('items.csv', b'a\n', content_type='text/csv'), {'max_bytes': 1}),
            ('encoding', SimpleUploadedFile('items.csv', b'\xff\xfe', content_type='text/csv'), {}),
            ('null-byte', SimpleUploadedFile('items.csv', b'a\x00,b\n', content_type='text/csv'), {}),
            ('columns', SimpleUploadedFile('items.csv', b'a,b\n1,2\n', content_type='text/csv'), {'max_columns': 1}),
            ('rows', SimpleUploadedFile('items.csv', b'a\n1\n2\n', content_type='text/csv'), {'max_rows': 1}),
            ('cell-length', SimpleUploadedFile('items.csv', b'a\n' + b'x' * 10 + b'\n', content_type='text/csv'), {'max_cell_length': 2}),
            ('formula', SimpleUploadedFile('items.csv', b'a\n=1+1\n', content_type='text/csv'), {}),
        ]
        for label, upload, kwargs in cases:
            with self.subTest(label=label), self.assertRaises(upload_security.UploadValidationError):
                upload_security.parse_csv_upload(upload, **kwargs)

    def test_validate_image_upload(self):
        self.assertEqual(
            upload_security.validate_image_upload(_image_upload(), max_bytes=1024),
            ('.png', 'image/png'),
        )
        with self.assertRaises(upload_security.UploadValidationError):
            upload_security.validate_image_upload(_image_upload(), max_bytes=1)
        with self.assertRaises(upload_security.UploadValidationError):
            upload_security.validate_image_upload(
                SimpleUploadedFile('bad.png', b'not-image'), max_bytes=1024,
            )
        jpeg = _image_upload('mismatch.png', 'JPEG')
        with self.assertRaises(upload_security.UploadValidationError):
            upload_security.validate_image_upload(jpeg, max_bytes=1024)

    def test_validate_media_upload(self):
        gif = _image_upload('a.gif', 'GIF')
        with self.assertRaises(upload_security.UploadValidationError):
            upload_security.validate_media_upload(
                gif, image_max_bytes=1024, video_max_bytes=1024, allow_gif=False,
            )
        mp4 = SimpleUploadedFile('a.mp4', b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 8)
        self.assertEqual(
            upload_security.validate_media_upload(mp4, image_max_bytes=1024, video_max_bytes=1024),
            ('.mp4', 'video/mp4'),
        )
        webm = SimpleUploadedFile('a.webm', b'\x1a\x45\xdf\xa3' + b'\x00' * 12)
        self.assertEqual(
            upload_security.validate_media_upload(webm, image_max_bytes=1024, video_max_bytes=1024),
            ('.webm', 'video/webm'),
        )
        for bad in (
            SimpleUploadedFile('a.mp4', b'bad'),
            SimpleUploadedFile('a.webm', b'bad'),
            SimpleUploadedFile('a.exe', b'bad'),
        ):
            with self.subTest(name=bad.name), self.assertRaises(upload_security.UploadValidationError):
                upload_security.validate_media_upload(
                    bad, image_max_bytes=1024, video_max_bytes=1024,
                )

    def test_strip_exif(self):
        png = _image_upload()
        self.assertIsInstance(upload_security.strip_exif(png), InMemoryUploadedFile)
        gif = _image_upload('a.gif', 'GIF')
        self.assertIs(upload_security.strip_exif(gif), gif)
        bad = SimpleUploadedFile('bad.png', b'not-image')
        self.assertIs(upload_security.strip_exif(bad), bad)


class CeleryTaskTests(SimpleTestCase):
    def setUp(self):
        class NamedTask(celery_task.CeleryTask):
            task_name = 'tests.named'
            queue = 'fast'

        class PlainTask(celery_task.CeleryTask):
            task_name = 'tests.plain'
            queue = None

        class OkTask(celery_task.CeleryTask):
            task_name = 'tests.ok'
            _task_func = None

            def exec(self, task_self, *args, **kwargs):
                return 'done'

        class FailingTask(celery_task.CeleryTask):
            task_name = 'tests.failing'
            _task_func = None
            calls = []

            def exec(self, task_self, *args, **kwargs):
                raise ValueError('boom')

            def on_soft_timeout(self, task_self, *args, **kwargs):
                self.calls.append('soft')

            def on_hard_timeout(self, task_self, *args, **kwargs):
                self.calls.append('hard')

            def on_failure(self, task_self, exception, *args, **kwargs):
                self.calls.append('failure')

            def on_cleanup(self, task_self, *args, **kwargs):
                self.calls.append('cleanup')

        self.NamedTask = NamedTask
        self.PlainTask = PlainTask
        self.OkTask = OkTask
        self.FailingTask = FailingTask
        self.NamedTask._task_func = None
        self.PlainTask._task_func = None

    def test_task_options_and_result(self):
        options = self.NamedTask._get_task_options()
        self.assertEqual(options['name'], 'tests.named')
        self.assertEqual(options['queue'], 'fast')
        self.assertEqual(options['soft_time_limit'], 300)
        self.assertEqual(options['retry_kwargs'], {'max_retries': 3})
        self.assertNotIn('queue', self.PlainTask._get_task_options())
        self.assertTrue(celery_task.CeleryTask._get_task_options()['name'].endswith('CeleryTask'))

        result = MagicMock()
        with patch.object(celery_task, 'AsyncResult', return_value=result) as async_result:
            self.assertIs(self.PlainTask.get_task_result('id'), result)
            async_result.assert_called_once_with('id')
        with patch.object(self.PlainTask, 'get_task_result', return_value=result):
            status = self.PlainTask.get_task_status('id')
        self.assertEqual(status['id'], 'id')
        self.assertEqual(status['state'], result.state)
        self.assertTrue(status['successful'])

    def test_register_and_dispatch(self):
        task_func = MagicMock()
        with patch.object(self.PlainTask, '_get_task_func', return_value=task_func) as get_func:
            self.assertIs(self.PlainTask.register(), task_func)
            self.assertIs(self.PlainTask.register(), task_func)
            get_func.assert_called_once()
        self.PlainTask._task_func = None

        with patch.object(self.PlainTask, 'register', return_value=task_func):
            self.PlainTask.run(1, key='v')
            task_func.delay.assert_called_once_with(1, key='v')
            task_func.reset_mock()
            self.PlainTask.run(1, queue='q')
            task_func.apply_async.assert_called_once_with(args=(1,), kwargs={}, queue='q')
            task_func.reset_mock()
            self.PlainTask.run_with_timeout(1, 2, 3)
            task_func.apply_async.assert_called_once_with(
                args=(3,), kwargs={}, soft_time_limit=1, time_limit=2,
            )
            task_func.reset_mock()
            self.PlainTask.run_at('eta', 4)
            task_func.apply_async.assert_called_once_with(args=(4,), kwargs={}, eta='eta')
            task_func.reset_mock()
            self.PlainTask.run_after(5, 6)
            task_func.apply_async.assert_called_once_with(args=(6,), kwargs={}, countdown=5)
            task_func.reset_mock()
            with patch.object(celery_task, 'crontab', return_value='cron') as cron:
                self.PlainTask.run_daily(hour=1, minute=2)
                cron.assert_called_once_with(hour=1, minute=2)
                task_func.apply_async.assert_called_once_with(args=(), kwargs={}, schedule='cron')
            task_func.reset_mock()
            with patch.object(celery_task, 'crontab', return_value='cron') as cron:
                self.PlainTask.run_weekly(day_of_week=1, hour=2, minute=3)
                cron.assert_called_once_with(day_of_week=1, hour=2, minute=3)
            task_func.reset_mock()
            self.PlainTask.run_interval(seconds=1, minutes=2, hours=3)
            task_func.apply_async.assert_called_once_with(args=(), kwargs={}, schedule=10921)
            task_func.AsyncResult.return_value.revoke.return_value = None
            self.assertTrue(self.PlainTask.revoke('tid', terminate=True))
            task_func.AsyncResult.assert_called_once_with('tid')
            task_func.AsyncResult.return_value.revoke.assert_called_once_with(terminate=True)

    def test_hooks_and_wrapper(self):
        instance = self.OkTask()
        with self.assertRaises(NotImplementedError):
            celery_task.CeleryTask().exec(SimpleNamespace())
        for hook, args in (
            (instance.on_soft_timeout, (SimpleNamespace(),)),
            (instance.on_hard_timeout, (SimpleNamespace(),)),
            (instance.on_failure, (SimpleNamespace(), ValueError('x'))),
            (instance.on_cleanup, (SimpleNamespace(),)),
        ):
            hook(*args)

        task_self = SimpleNamespace(request=SimpleNamespace(id='tid', delivery_info={'routing_key': 'q'}))
        with patch.object(celery_task, 'shared_task', side_effect=lambda **options: (lambda fn: fn)), \
                patch.object(celery_task.signal, 'SIGUSR1', 10, create=True), \
                patch.object(celery_task.signal, 'signal', return_value='old'):
            wrapper = self.OkTask._get_task_func()
            self.assertEqual(wrapper(task_self, 1), 'done')

            failing = self.FailingTask()
            failing_wrapper = self.FailingTask._get_task_func()
            with self.assertRaises(ValueError):
                failing_wrapper(task_self)
            self.assertEqual(failing.calls[-2:], ['failure', 'cleanup'])


class CacheUtilityTests(SimpleTestCase):
    def test_cache_helpers(self):
        master = MagicMock()
        slave = MagicMock()
        local = MagicMock()
        with patch('utils.cache._get_master_slave', return_value=(master, slave)), \
                patch('utils.cache.caches', {'local': local}):
            cache = Cache('p')
            self.assertEqual(cache._get_key('a'), 'p:a')
            self.assertEqual(cache.get_many([]), {})
            slave.get_many.return_value = {'p:a': 1}
            self.assertEqual(cache.get_many(['a']), {'a': 1})

            local.get.return_value = 'l1'
            self.assertEqual(cache.two_level_get('k'), 'l1')
            local.get.return_value = None
            slave.get.return_value = 'l2'
            self.assertEqual(cache.two_level_get('k'), 'l2')
            local.set.assert_called_with('p:k', 'l2', 300)

            cache.two_level_set('k', 'v', 10)
            master.set.assert_called_with('p:k', 'v', 10)
            local.set.assert_called_with('p:k', 'v', 10)
            cache.two_level_delete('k')
            master.delete.assert_called_with('p:k')
            local.delete.assert_called_with('p:k')
            cache.incr('n', 2)
            master.incr.assert_called_with('p:n', 2)
            cache.decr('n', 3)
            master.decr.assert_called_with('p:n', 3)

            cache._local = None
            slave.get.return_value = 'fallback'
            self.assertEqual(cache.two_level_get('x'), 'fallback')

    def test_clear_by_prefix_unsupported_backend(self):
        with patch('utils.cache._get_master_slave', return_value=(MagicMock(), MagicMock())), \
                patch('utils.cache.caches', {}), \
                patch.object(settings, 'CACHES', {
                    'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'},
                }):
            Cache('p').clear_by_prefix('x')

    def test_cache_decorator(self):
        master = MagicMock()
        slave = MagicMock()
        with patch('utils.cache._get_master_slave', return_value=(master, slave)), \
                patch('utils.cache.caches', {}):
            cache = Cache('p')
            func = MagicMock(return_value='value')
            wrapped = cache.cache_decorator('k', timeout=5)(func)
            slave.get.return_value = None
            self.assertEqual(wrapped(1, b=2), 'value')
            master.set.assert_called_once_with('p:k:1:b:2', 'value', 5)

            slave.get.return_value = 'cached'
            self.assertEqual(wrapped(1, b=2), 'cached')
            self.assertEqual(func.call_count, 1)

            slave.get.return_value = None
            func.return_value = None
            master.set.reset_mock()
            self.assertIsNone(wrapped(3))
            master.set.assert_not_called()

    def test_get_or_set_with_lock(self):
        master = MagicMock()
        slave = MagicMock()
        client = MagicMock()
        with patch('utils.cache._get_master_slave', return_value=(master, slave)), \
                patch('utils.cache.caches', {}), \
                patch('django_redis.get_redis_connection', return_value=client), \
                patch('utils.cache.random.randint', return_value=0), \
                patch('utils.cache._time.sleep'):
            cache = Cache('p')

            slave.get.return_value = 'cached'
            self.assertEqual(cache.get_or_set_with_lock('k', 10, lambda: 'unused'), 'cached')
            slave.get.return_value = NULL_PLACEHOLDER
            self.assertIsNone(cache.get_or_set_with_lock('k', 10, lambda: 'unused'))

            slave.get.return_value = None
            client.set.return_value = True
            master.get.return_value = None
            fetch = MagicMock(return_value='fresh')
            self.assertEqual(cache.get_or_set_with_lock('k', 10, fetch), 'fresh')
            master.set.assert_called_with('p:k', 'fresh', 10)
            client.delete.assert_called_with('p:k:lock')

            master.get.return_value = 'master-value'
            fetch.reset_mock()
            self.assertEqual(cache.get_or_set_with_lock('k', 10, fetch), 'master-value')
            fetch.assert_not_called()

            master.get.return_value = None
            fetch.return_value = None
            self.assertIsNone(cache.get_or_set_with_lock('k', 10, fetch))
            master.set.assert_called_with('p:k', NULL_PLACEHOLDER, 60)

            client.set.return_value = False
            slave.get.side_effect = [None, None, 'waited']
            self.assertEqual(cache.get_or_set_with_lock('k', 10, lambda: 'unused', retry_times=3), 'waited')
            slave.get.side_effect = None
            fetch.reset_mock()
            fetch.return_value = 'fallback'
            self.assertEqual(cache.get_or_set_with_lock('k', 10, fetch, retry_times=2), 'fallback')

        with patch('utils.cache._get_master_slave', return_value=(master, slave)), \
                patch('utils.cache.caches', {}), \
                patch('django_redis.get_redis_connection', side_effect=ImportError), \
                patch('utils.cache.random.randint', return_value=0):
            cache = Cache('p')
            slave.get.return_value = None
            master.add.return_value = False
            self.assertEqual(cache.get_or_set_with_lock('k', 10, lambda: 'direct'), 'direct')


class SearchServiceTests(SimpleTestCase):
    def test_sanitize(self):
        self.assertEqual(_sanitize(None), '')
        self.assertEqual(_sanitize('  A%_\\\'"; B  '), 'a b')
        self.assertEqual(len(_sanitize('x' * 200)), 100)

    def test_short_query_and_cache_hit(self):
        with patch('utils.cache.Cache') as cache_cls:
            cache_cls.return_value.get_json.return_value = None
            result = GoodsSearchService.search('a')
            self.assertEqual(result['items'], [])
            self.assertEqual(result['total'], 0)

            payload = {'items': [], 'total': 2, 'page': 1, 'per_page': 20, 'facets': {}}
            cache_cls.return_value.get_json.return_value = payload
            self.assertIs(GoodsSearchService.search('ab'), payload)

    def test_suggest(self):
        with patch('apps.goods.models.SPU.objects.filter') as filtered:
            self.assertEqual(GoodsSearchService.suggest('a'), [])
            filtered.assert_not_called()
            filtered.return_value.values_list.return_value.distinct.return_value.__getitem__.return_value = ['A']
            self.assertEqual(GoodsSearchService.suggest('ab'), ['A'])


class PaymentPureFunctionTests(SimpleTestCase):
    def test_extract_helpers(self):
        service = PaymentService
        self.assertEqual(
            service._extract_gateway_id('mock', {'gateway_payment_id': 'm1'}), 'm1',
        )
        self.assertEqual(
            service._extract_gateway_id('stripe', {'data': {'object': {'id': 's1'}}}), 's1',
        )
        self.assertEqual(
            service._extract_gateway_id('paypal', {'resource': {'id': 'p1'}}), 'p1',
        )
        self.assertEqual(service._extract_gateway_id('alipay', {'trade_no': 'a1'}), 'a1')
        self.assertEqual(
            service._extract_gateway_id('creem', {'object': {'id': 'c1'}}), 'c1',
        )
        self.assertEqual(service._extract_gateway_id('unknown', {}), '')

        self.assertEqual(service._extract_event_id('stripe', {'id': 'e1'}), 'e1')
        self.assertEqual(service._extract_event_id('alipay', {'notify_id': 'n1'}), 'n1')
        self.assertEqual(service._extract_event_id('mock', {'event_id': 'm1'}), 'm1')
        self.assertEqual(
            service._extract_event_id('creem', {'eventType': 'paid', 'object': {'id': 'c1'}}),
            'paid:c1',
        )
        self.assertEqual(service._extract_event_id('unknown', {}), '')

        self.assertEqual(service._extract_amount('mock', {'amount': 2, 'currency': 'usd'}), (2, 'USD'))
        self.assertEqual(
            service._extract_amount('stripe', {'data': {'object': {'amount': 250, 'currency': 'usd'}}}),
            (2.5, 'USD'),
        )
        self.assertEqual(
            service._extract_amount('paypal', {'resource': {'amount': {'value': '3', 'currency_code': 'eur'}}}),
            (3.0, 'EUR'),
        )
        self.assertEqual(service._extract_amount('alipay', {'total_amount': '4'}), (4.0, None))
        self.assertEqual(service._extract_amount('unknown', {}), (None, None))

    def test_refund_helpers(self):
        with patch('apps.payment.services.uuid.uuid4', return_value=SimpleNamespace(hex='abc')):
            self.assertEqual(PaymentService._normalize_refund_idempotency_key(None), 'legacy-abc')
        with self.assertRaises(ValueError):
            PaymentService._normalize_refund_idempotency_key(' spaced ')
        with self.assertRaises(ValueError):
            PaymentService._normalize_refund_idempotency_key('bad key')
        self.assertEqual(PaymentService._normalize_refund_idempotency_key('valid_key-1'), 'valid_key-1')

        refund = SimpleNamespace(
            amount=Decimal('5.00'),
            payment=SimpleNamespace(currency='usd'),
        )
        self.assertEqual(PaymentService._classify_refund_result(refund, None), RefundStatus.UNKNOWN)
        self.assertEqual(
            PaymentService._classify_refund_result(refund, {'status': 'failed'}), RefundStatus.FAILED,
        )
        self.assertEqual(
            PaymentService._classify_refund_result(refund, {'status': 'pending'}), RefundStatus.UNKNOWN,
        )
        self.assertEqual(
            PaymentService._classify_refund_result(refund, {'status': 'success', 'amount': 'x'}),
            RefundStatus.UNKNOWN,
        )
        self.assertEqual(
            PaymentService._classify_refund_result(refund, {'status': 'success', 'amount': '5.00', 'currency': 'usd'}),
            RefundStatus.SUCCEEDED,
        )

        with patch('apps.payment.services.PaymentGatewayFactory.get_gateway') as get_gateway:
            self.assertFalse(PaymentService._verify_signature('mock', '{}', ''))
            get_gateway.return_value.verify_webhook.return_value = True
            self.assertTrue(PaymentService._verify_signature('mock', '{}', 'sig'))
            get_gateway.side_effect = ValueError('unknown')
            self.assertFalse(PaymentService._verify_signature('mock', '{}', 'sig'))
