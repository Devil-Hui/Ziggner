import os
import tempfile
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.conf import settings
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from django.test import SimpleTestCase
from rest_framework import exceptions as drf_exceptions

from utils import exceptions as error_utils
from utils import storage, upload_async, versioned_router

pytestmark = pytest.mark.unit


class VersionedRouterTests(SimpleTestCase):
    def test_registration_and_urlpatterns(self):
        router = versioned_router.VersionedAPIRouter()
        router.register('users', 'apps.users.urls')
        router.register_v1('legacy', 'apps.users.legacy_urls')
        router.register_v2('modern', 'apps.users.modern_urls')
        self.assertEqual(
            router.get_app_list(),
            [
                {'name': 'users', 'shared': True},
                {'name': 'legacy', 'version': 'v1'},
            ],
        )
        with patch('utils.versioned_router.path') as path, \
                patch('utils.versioned_router.include') as include:
            include.side_effect = lambda conf: f'include:{conf}'
            patterns = router.get_urlpatterns()
            self.assertEqual(len(patterns), 2)
            path.assert_any_call('api/v1/users/', 'include:apps.users.urls')
            path.assert_any_call('api/v1/legacy/', 'include:apps.users.legacy_urls')
            self.assertEqual(
                router._get_urls_for_version('api/v2', 'v2')[0],
                path.return_value,
            )


class StorageTests(SimpleTestCase):
    def test_media_key_and_base_checks(self):
        now = datetime(2026, 12, 16, tzinfo=timezone.utc)
        with patch('utils.storage._uuid.uuid4', return_value=SimpleNamespace(hex='abc')):
            self.assertEqual(
                storage.media_key('/products/', '.webp', now=now),
                'products/2026/12/16/abc.webp',
            )
            self.assertEqual(
                storage.media_key('avatars', '', now=now),
                'avatars/2026/12/16/abc',
            )
        class StubStorage(storage.BaseStorage):
            def upload(self, file_name, file_content, content_type=None):
                return {}

            def delete(self, file_name):
                return True

            def get_url(self, file_name):
                return file_name

        base = StubStorage()
        base.check_file_size(1)
        with patch.object(storage.settings, 'FILE_STORAGE_MAX_SIZE', 1, create=True):
            self.assertGreater(StubStorage().max_file_size, 0)
            with self.assertRaises(ValueError):
                StubStorage().check_file_size(2 * 1024 * 1024)
        with patch.object(storage.settings, 'FILE_STORAGE_ALLOWED_TYPES', ['image/png'], create=True):
            base.check_file_type('image/png')
            with self.assertRaises(ValueError):
                base.check_file_type('application/exe')

    def test_local_storage(self):
        default_storage = MagicMock()
        default_storage.url.return_value = '/media/a.png'
        with patch('django.core.files.storage.default_storage', default_storage), \
                patch.object(storage.settings, 'PUBLIC_MEDIA_URL', 'https://cdn.example.com', create=True):
            local = storage.LocalStorage()
            self.assertEqual(
                local.upload('a.png', b'data', 'image/png'),
                {'url': 'https://cdn.example.com/media/a.png', 'message': '上传成功'},
            )
            self.assertEqual(local.get_url('a.png'), 'https://cdn.example.com/media/a.png')
            self.assertTrue(local.delete('a.png'))
            default_storage.save.assert_called_once()
            default_storage.url.assert_called_with('a.png')
            default_storage.delete.assert_called_once_with('a.png')
            default_storage.save.side_effect = OSError('disk full')
            self.assertIsNone(local.upload('b.png', b'data')['url'])
            default_storage.delete.side_effect = OSError('disk full')
            self.assertFalse(local.delete('b.png'))

    def test_r2_storage_and_factory(self):
        client = MagicMock()
        with patch('boto3.client', return_value=client), \
                patch.object(storage.settings, 'R2_ACCOUNT_ID', 'acct', create=True), \
                patch.object(storage.settings, 'R2_BUCKET', 'bucket', create=True), \
                patch.object(storage.settings, 'R2_PUBLIC_URL', 'https://cdn.example.com', create=True):
            r2 = storage.R2Storage()
            self.assertEqual(
                r2.upload('a.png', b'data', 'image/png'),
                {'url': 'https://cdn.example.com/a.png', 'message': '上传成功'},
            )
            self.assertEqual(r2.get_url('a.png'), 'https://cdn.example.com/a.png')
            self.assertTrue(r2.delete('a.png'))
            client.put_object.assert_called_once_with(
                Bucket='bucket', Key='a.png', Body=b'data', ContentType='image/png',
            )
            client.delete_object.assert_called_once_with(Bucket='bucket', Key='a.png')
            client.put_object.side_effect = RuntimeError('r2 down')
            self.assertIsNone(r2.upload('b.png', b'data')['url'])
            client.delete_object.side_effect = RuntimeError('r2 down')
            self.assertFalse(r2.delete('b.png'))

        with patch('utils.storage.__storage__', None), \
                patch.object(storage.settings, 'FILE_STORAGE', 'r2'), \
                patch('utils.storage.R2Storage') as r2_cls:
            self.assertIs(storage.get_storage(), r2_cls.return_value)
            self.assertIs(storage.get_storage(), r2_cls.return_value)
            r2_cls.assert_called_once()

        with patch('utils.storage.__storage__', None), \
                patch.object(storage.settings, 'FILE_STORAGE', 'local'), \
                patch('utils.storage.LocalStorage') as local_cls:
            self.assertIs(storage.get_storage(), local_cls.return_value)


class UploadAsyncTests(SimpleTestCase):
    def test_helpers_and_enqueue(self):
        with patch.object(upload_async.settings, 'ASYNC_UPLOAD_ENABLED', True):
            self.assertTrue(upload_async.async_upload_enabled())
        with patch.object(upload_async.settings, 'ASYNC_UPLOAD_ENABLED', False):
            self.assertFalse(upload_async.async_upload_enabled())

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(upload_async.settings, 'MEDIA_ROOT', directory):
                path = upload_async._tmp_path('id', '.png')
            self.assertTrue(path.endswith(os.path.join('.tmp_uploads', 'id.png')))

        conn = MagicMock()
        with patch('django_redis.get_redis_connection', return_value=conn):
            conn.eval.return_value = 1
            self.assertTrue(upload_async._acquire_slot())
            conn.eval.return_value = 0
            self.assertFalse(upload_async._acquire_slot())
            upload_async._release_slot()
            conn.decr.assert_called_once_with(upload_async.UPLOAD_SEMAPHORE_KEY)
        with patch('django_redis.get_redis_connection', side_effect=RuntimeError):
            self.assertTrue(upload_async._acquire_slot())
            upload_async._release_slot()

        file_obj = SimpleNamespace(name='photo.png', read=lambda: b'payload')
        with patch.object(upload_async, '_tmp_path', return_value=os.path.join(tempfile.gettempdir(), 'ziggner-enqueue.png')), \
                patch.object(upload_async.process_media_upload, 'delay') as delay:
            upload_id = upload_async.enqueue_media_upload(file_obj, 'products', 'image/png')
            self.assertEqual(len(upload_id), 32)
            delay.assert_called_once_with(upload_id, 'products', '.png', 'image/png')
        os.remove(os.path.join(tempfile.gettempdir(), 'ziggner-enqueue.png'))

    def test_process_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = os.path.join(directory, 'id.png')
            with open(tmp, 'wb') as stream:
                stream.write(b'payload')
            default_storage = MagicMock()
            default_storage.save.return_value = 'products/id.png'
            default_storage.url.return_value = 'https://cdn/products/id.png'
            with patch.object(upload_async, '_acquire_slot', return_value=True), \
                    patch.object(upload_async, '_tmp_path', return_value=tmp), \
                    patch('utils.storage.media_key', return_value='products/id.png'), \
                    patch('django.core.files.storage.default_storage', default_storage), \
                    patch.object(upload_async.cache, 'set') as cache_set, \
                    patch.object(upload_async, '_release_slot') as release:
                url = upload_async.process_media_upload.run('id', 'products', '.png', 'image/png')
                self.assertEqual(url, 'https://cdn/products/id.png')
                cache_set.assert_called_once_with(
                    'upload:result:id',
                    {
                        'status': 'done',
                        'url': 'https://cdn/products/id.png',
                        'key': 'products/id.png',
                    },
                    upload_async.UPLOAD_RESULT_TTL,
                )
                release.assert_called_once()
            self.assertFalse(os.path.exists(tmp))

        with patch.object(upload_async, '_acquire_slot', return_value=False), \
                patch.object(upload_async.process_media_upload, 'retry', side_effect=RuntimeError('retry')) as retry:
            with self.assertRaisesMessage(RuntimeError, 'retry'):
                upload_async.process_media_upload.run('id', 'products', '.png', 'image/png')
            retry.assert_called_once_with(countdown=1)

        cache_mock = MagicMock()
        cache_mock.get.return_value = {'status': 'done'}
        with patch.object(upload_async, 'cache', cache_mock):
            self.assertEqual(upload_async.get_upload_status('id'), {'status': 'done'})
            cache_mock.get.assert_called_once_with('upload:result:id')


class ExceptionEnvelopeTests(SimpleTestCase):
    def test_all_exception_categories(self):
        cases = [
            (drf_exceptions.ValidationError({'f': ['bad']}), 'VALIDATION_ERROR', 400),
            (drf_exceptions.NotAuthenticated(), 'UNAUTHORIZED', 401),
            (drf_exceptions.AuthenticationFailed('bad token'), 'AUTH_FAILED', 401),
            (drf_exceptions.PermissionDenied('nope'), 'PERMISSION_DENIED', 403),
            (drf_exceptions.Throttled(30), 'RATE_LIMITED', 429),
            (drf_exceptions.NotFound(), 'NOT_FOUND', 404),
            (Http404(), 'NOT_FOUND', 404),
            (drf_exceptions.APIException('boom'), 'INTERNAL_ERROR', 500),
            (DjangoPermissionDenied('nope'), 'PERMISSION_DENIED', 403),
            (DjangoValidationError(['bad']), 'VALIDATION_ERROR', 400),
            (ValueError('bad'), 'BAD_REQUEST', 400),
            (RuntimeError('unknown'), 'INTERNAL_ERROR', 500),
        ]
        for exc, code, status in cases:
            with self.subTest(code=code):
                envelope = error_utils.exception_to_envelope(
                    exc, request_id='r', include_details=True, debug=True,
                )
                self.assertEqual(envelope['code'], code)
                self.assertEqual(envelope['http_status'], status)
                self.assertEqual(envelope['request_id'], 'r')

        legacy = error_utils.BusinessException('STOCK_INSUFFICIENT', 'empty', code=409)
        self.assertEqual(legacy.status_code, 409)
        self.assertEqual(legacy.error_code, 'STOCK_INSUFFICIENT')
        with self.assertRaises(drf_exceptions.APIException):
            error_utils.raise_business(error_code=error_utils.ErrorCodes.CONFLICT)
