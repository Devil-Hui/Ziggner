from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError as DRFValidationError

from apps.goods import services as goods_services
from apps.goods.models import Category, SPU, SPUStatus
from apps.order.services import _order_to_dict
from apps.promotion.models import DiscountType
from apps.promotion.services import (
    CouponApplicationService,
    PromotionService,
    _coupon_to_dict,
)
from utils import client_ip, html_sanitize, json_validators, sliding_window
from utils import token_bucket, url_security
from utils.api_exception import custom_exception_handler
from utils.exceptions import (
    BusinessException,
    ErrorCodes,
    api_error_response,
    build_error_envelope,
    exception_to_envelope,
    flatten_errors,
    raise_business,
)

pytestmark = [pytest.mark.unit, pytest.mark.integration]


class PricingAndApplicationTests(SimpleTestCase):
    def test_calc_discount_branches(self):
        fixed = SimpleNamespace(
            min_amount=Decimal('100'),
            discount_type=DiscountType.FIXED,
            amount=Decimal('10'),
            max_discount=None,
        )
        self.assertEqual(PromotionService.calc_discount(fixed, Decimal('99')), Decimal('0'))
        self.assertEqual(PromotionService.calc_discount(fixed, Decimal('150')), Decimal('10'))

        percent = SimpleNamespace(
            min_amount=Decimal('100'),
            discount_type=DiscountType.PERCENT,
            amount=Decimal('10'),
            max_discount=None,
        )
        self.assertEqual(PromotionService.calc_discount(percent, Decimal('150')), Decimal('15'))
        percent.max_discount = Decimal('12')
        self.assertEqual(PromotionService.calc_discount(percent, Decimal('150')), Decimal('12'))

    def test_coupon_to_dict(self):
        now = timezone.now()
        coupon = SimpleNamespace(
            id=7,
            name='coupon',
            code='C7',
            discount_type=DiscountType.FIXED,
            amount=Decimal('5.50'),
            min_amount=Decimal('1'),
            max_discount=None,
            total_count=10,
            claimed_count=3,
            stackable=True,
            target_audience='all',
            start_time=now,
            end_time=now,
            is_active=True,
            created_at=now,
        )
        data = _coupon_to_dict(coupon)
        self.assertEqual(data['id'], 7)
        self.assertEqual(data['remaining'], 7)
        self.assertEqual(data['amount'], 5.5)
        self.assertIsNone(data['max_discount'])

    def test_audience_allows(self):
        with patch('apps.order.models.Order.objects.filter') as filtered:
            filtered.return_value.exists.return_value = False
            coupon = SimpleNamespace(target_audience=' ALL ')
            self.assertTrue(PromotionService._audience_allows(None, coupon))
            coupon.target_audience = 'new-users'
            self.assertTrue(PromotionService._audience_allows(None, coupon))
            coupon.target_audience = 'returning-users'
            self.assertFalse(PromotionService._audience_allows(None, coupon))
            coupon.target_audience = 'unknown'
            self.assertFalse(PromotionService._audience_allows(None, coupon))
            filtered.return_value.exists.return_value = True
            coupon.target_audience = 'new-users'
            self.assertFalse(PromotionService._audience_allows(None, coupon))
            coupon.target_audience = 'returning-users'
            self.assertTrue(PromotionService._audience_allows(None, coupon))

    def test_snapshot_and_validate_payload(self):
        now = timezone.now()
        application = SimpleNamespace(
            coupon_name='name',
            coupon_code='code',
            discount_type=DiscountType.FIXED,
            amount=Decimal('3'),
            min_amount=Decimal('1'),
            max_discount=None,
            stackable=False,
            total_count=5,
            per_user_limit=1,
            start_time=now,
            end_time=now,
            applicable_categories=[1],
            applicable_products=[2],
            applicable_brands=[3],
            target_audience='all',
        )
        snapshot = CouponApplicationService._snapshot(application)
        self.assertEqual(snapshot['amount'], '3')
        self.assertEqual(snapshot['start_time'], now.isoformat())
        self.assertIsNone(snapshot['max_discount'])

        data = {
            'start_time': now,
            'end_time': now + timezone.timedelta(days=1),
            'total_count': 5,
            'per_user_limit': 1,
            'amount': Decimal('3'),
            'min_amount': Decimal('1'),
            'discount_type': DiscountType.FIXED,
            'target_audience': 'all',
            'applicable_categories': [2, 2],
            'applicable_products': [2],
            'applicable_brands': [2],
        }
        manager = MagicMock()
        manager.count.return_value = 1
        with patch('apps.goods.models.Category.objects.filter', return_value=manager), \
                patch('apps.goods.models.SPU.objects.filter', return_value=manager), \
                patch('apps.goods.models.Brand.objects.filter', return_value=manager):
            CouponApplicationService._validate_payload(data)
        self.assertEqual(data['applicable_categories'], [2])

        invalid = dict(data, start_time=now + timezone.timedelta(days=2))
        with self.assertRaises(ValueError):
            CouponApplicationService._validate_payload(invalid)
        invalid = dict(data, per_user_limit=6)
        with self.assertRaises(ValueError):
            CouponApplicationService._validate_payload(invalid)
        invalid = dict(data, amount=Decimal('0'))
        with self.assertRaises(ValueError):
            CouponApplicationService._validate_payload(invalid)
        invalid = dict(data, discount_type=DiscountType.PERCENT, amount=Decimal('101'))
        with self.assertRaises(ValueError):
            CouponApplicationService._validate_payload(invalid)
        invalid = dict(data, target_audience='nobody')
        with self.assertRaises(ValueError):
            CouponApplicationService._validate_payload(invalid)


class GoodsPureLogicTests(SimpleTestCase):
    def test_build_category_tree(self):
        categories = [
            SimpleNamespace(id=1, parent_id=None, name='root', level=1, is_active=True),
            SimpleNamespace(id=2, parent_id=1, name='child', level=2, is_active=True),
            SimpleNamespace(id=3, parent_id=2, name='leaf', level=3, is_active=True),
        ]
        tree = goods_services.GoodsCacheService._build_category_tree(categories)
        self.assertEqual(tree[0]['name'], 'root')
        self.assertEqual(tree[0]['children'][0]['children'][0]['id'], 3)
        self.assertEqual(goods_services.GoodsCacheService._build_category_tree([]), [])

    def test_compute_promo_tags(self):
        with patch('apps.goods.models.SKU.objects.filter') as sku_filter, \
                patch.object(goods_services, '_get_active_activity_index', return_value={2}), \
                patch.object(goods_services, '_get_active_coupon_index', return_value={
                    'spu': set(), 'cat': {9}, 'brand': set(), 'global': False,
                }):
            sku_filter.return_value.values_list.return_value = [1]
            items = [
                {'id': 1, 'category_id': 1, 'brand_id': 1},
                {'id': 2, 'category_id': 2, 'brand_id': 2},
                {'id': 3, 'category_id': 9, 'brand_id': 2},
            ]
            tags = goods_services.GoodsQueryService.compute_promo_tags(items)
        self.assertEqual(tags[1][0]['type'], 'primary')
        self.assertEqual(tags[2][0]['type'], 'primary')
        self.assertEqual(tags[3][0]['type'], 'secondary')
        self.assertEqual(goods_services.GoodsQueryService.compute_promo_tags([]), {})

    def test_spu_status_cache(self):
        with patch.object(goods_services, '_goods_cache') as cache:
            cache.get.return_value = 'on_sale'
            cache.get_many.return_value = {'status:5': 'on_sale'}
            self.assertEqual(goods_services.SPUStatusCache._key(5), 'spu:status:5')
            goods_services.SPUStatusCache.set(5, 'on_sale')
            cache.set.assert_called_once_with('status:5', 'on_sale', 3600)
            self.assertEqual(goods_services.SPUStatusCache.get(5), 'on_sale')
            self.assertEqual(goods_services.SPUStatusCache.get_bulk([5]), {5: 'on_sale'})
            self.assertEqual(goods_services.SPUStatusCache.get_bulk([]), {})
            goods_services.SPUStatusCache.invalidate(5)
            cache.delete.assert_called_once_with('status:5')

    def test_spu_state_machine(self):
        user = get_user_model()(pk=1, username='state-machine-user')
        with patch.object(SPU, 'save') as save:
            spu = SPU(name='p', status=SPUStatus.DRAFT, product_kind='virtual')
            spu.submit_for_review(user)
            self.assertEqual(spu.status, SPUStatus.SUBMITTED)
            self.assertTrue(save.called)

            spu = SPU(name='p', status=SPUStatus.SUBMITTED)
            spu.approve(user, 'ok')
            self.assertEqual(spu.status, SPUStatus.APPROVED)
            spu = SPU(name='p', status=SPUStatus.SUBMITTED)
            spu.reject(user, 'no')
            self.assertEqual(spu.status, SPUStatus.REJECTED)

            spu = SPU(name='p', status=SPUStatus.DRAFT)
            spu.put_on_sale()
            self.assertEqual(spu.status, SPUStatus.ON_SALE)
            spu.put_off_sale()
            self.assertEqual(spu.status, SPUStatus.OFF_SALE)
            spu = SPU(name='p', status=SPUStatus.ON_SALE)
            spu.suspend()
            self.assertEqual(spu.status, SPUStatus.SUSPENDED)
            spu.resume()
            self.assertEqual(spu.status, SPUStatus.ON_SALE)

            invalid = [
                (SPU(name='p', status=SPUStatus.ON_SALE), 'submit_for_review', (user,)),
                (SPU(name='p', status=SPUStatus.DRAFT), 'approve', (user,)),
                (SPU(name='p', status=SPUStatus.DRAFT), 'reject', (user,)),
                (SPU(name='p', status=SPUStatus.SUBMITTED), 'put_on_sale', ()),
                (SPU(name='p', status=SPUStatus.DRAFT), 'put_off_sale', ()),
                (SPU(name='p', status=SPUStatus.DRAFT), 'suspend', ()),
                (SPU(name='p', status=SPUStatus.DRAFT), 'resume', ()),
            ]
            for instance, method, args in invalid:
                with self.subTest(method=method, status=instance.status):
                    with self.assertRaises(ValueError):
                        getattr(instance, method)(*args)

    def test_category_clean_rules(self):
        root = Category(name='root')
        root.clean()
        self.assertEqual(root.level, 1)

        parent = Category(name='parent', level=3)
        child = Category(name='child', parent=parent)
        with self.assertRaises(ValidationError):
            child.clean()

        cycle = Category(name='cycle', pk=1)
        cycle.parent = cycle
        with self.assertRaises(ValidationError):
            cycle.clean()


class OrderPureLogicTests(SimpleTestCase):
    def test_order_to_dict(self):
        now = timezone.now()
        order = SimpleNamespace(
            id=1,
            order_no='NO1',
            user_id=2,
            status='pending_payment',
            total_amount=Decimal('10.00'),
            actual_amount=Decimal('9.00'),
            shipping_name='n',
            shipping_phone='p',
            shipping_address='a',
            payment_method='',
            payment_status='unpaid',
            payment_no='',
            paid_at=None,
            tracking_no='',
            shipped_at=None,
            delivered_at=None,
            completed_at=None,
            cancelled_at=None,
            cancel_reason='',
            buyer_remark='',
            created_at=now,
            updated_at=now,
        )
        data = _order_to_dict(order)
        self.assertEqual(data['order_no'], 'NO1')
        self.assertEqual(data['total_amount'], 10.0)
        self.assertEqual(data['created_at'], now)


class SecurityUtilsTests(SimpleTestCase):
    def test_sanitize_link_url(self):
        self.assertEqual(url_security.sanitize_link_url(''), '')
        self.assertEqual(url_security.sanitize_link_url('/products'), '/products')
        self.assertEqual(url_security.sanitize_link_url('https://example.com/a'), 'https://example.com/a')
        self.assertEqual(url_security.sanitize_link_url('javascript:alert(1)'), '')
        self.assertEqual(url_security.sanitize_link_url('data:text/html,x'), '')
        self.assertEqual(url_security.sanitize_link_url('ftp://example.com'), '')

    def test_safe_redirect(self):
        self.assertFalse(url_security.is_safe_redirect(''))
        self.assertTrue(url_security.is_safe_redirect('/cart'))
        self.assertFalse(url_security.is_safe_redirect('javascript:alert(1)'))
        self.assertTrue(url_security.is_safe_redirect('https://shop.example.com', allowed_hosts={'shop.example.com'}))
        self.assertFalse(url_security.is_safe_redirect('https://evil.com', allowed_hosts={'shop.example.com'}))
        self.assertEqual(
            url_security.sanitize_redirect_url('https://shop.example.com', allowed_hosts={'shop.example.com'}),
            'https://shop.example.com',
        )
        self.assertEqual(url_security.sanitize_redirect_url('https://evil.com', allowed_hosts={'shop.example.com'}), '')

    def test_token_bucket(self):
        self.assertEqual(token_bucket.allow('no-capacity', 0), (True, 0.0, 0.0))
        with patch.object(token_bucket, '_degraded', return_value=True):
            self.assertEqual(token_bucket.allow('degraded', 5), (True, 5, 0.0))
        with patch.object(token_bucket, '_degraded', return_value=False), \
                patch.object(token_bucket, '_redis_eval') as redis_eval:
            redis_eval.return_value.eval.return_value = [1, 2.5, 0]
            allowed, remaining, retry = token_bucket.allow('ok', 5)
            self.assertTrue(allowed)
            self.assertEqual(remaining, 2.5)
            self.assertEqual(retry, 0)
            redis_eval.return_value.eval.return_value = [0, 0, 1.5]
            allowed, remaining, retry = token_bucket.allow('limited', 5)
            self.assertFalse(allowed)
            self.assertEqual(retry, 1.5)
            redis_eval.return_value.eval.side_effect = RuntimeError('redis down')
            self.assertTrue(token_bucket.allow('fail-open', 5)[0])

    def test_sliding_window(self):
        with patch.object(sliding_window, '_redis_client', return_value=None), \
                patch.object(sliding_window, 'cache') as cache:
            cache.add.return_value = True
            self.assertTrue(sliding_window.check_sliding_window('a', max_count=2))
            cache.add.return_value = False
            cache.incr.return_value = 2
            self.assertTrue(sliding_window.check_sliding_window('b', max_count=2))
            cache.incr.return_value = 3
            self.assertFalse(sliding_window.check_sliding_window('c', max_count=2))
            cache.incr.side_effect = ValueError
            cache.set.reset_mock()
            self.assertTrue(sliding_window.check_sliding_window('d', max_count=2))
            self.assertTrue(cache.set.called)
            cache.add.side_effect = RuntimeError('cache down')
            self.assertTrue(sliding_window.check_sliding_window('e', max_count=2))
            with self.assertRaises(sliding_window.RateLimitBackendUnavailable):
                sliding_window.check_sliding_window('f', max_count=2, fail_open=False)

    def test_json_validators(self):
        self.assertEqual(json_validators.validate_specs([{'name': 'c', 'values': ['r']}]), [{'name': 'c', 'values': ['r']}])
        for bad in ({}, [1], [{'values': ['r']}], [{'name': 'c'}], [{'name': 'c', 'values': []}],
                    [{'name': 'c', 'values': [1]}]):
            with self.assertRaises(serializers.ValidationError):
                json_validators.validate_specs(bad)
        self.assertEqual(json_validators.validate_spec_values({'c': 'r'}), {'c': 'r'})
        with self.assertRaises(serializers.ValidationError):
            json_validators.validate_spec_values([])
        with self.assertRaises(serializers.ValidationError):
            json_validators.validate_spec_values({'c': 1})
        address = {'name': 'n', 'phone': 'p', 'city': 'c', 'state': 's', 'zip_code': 'z', 'address': 'a'}
        self.assertEqual(json_validators.validate_shipping_address(address), address)
        with self.assertRaises(serializers.ValidationError):
            json_validators.validate_shipping_address({})
        self.assertEqual(json_validators.validate_tags(['a']), ['a'])
        with self.assertRaises(serializers.ValidationError):
            json_validators.validate_tags([1])
        with self.assertRaises(serializers.ValidationError):
            json_validators.validate_tags(list(range(21)))
        self.assertEqual(json_validators.validate_evidence(['https://x']), ['https://x'])
        with self.assertRaises(serializers.ValidationError):
            json_validators.validate_evidence([1])

    def test_client_ip(self):
        request = SimpleNamespace(META={
            'REMOTE_ADDR': '1.2.3.4',
            'HTTP_X_FORWARDED_FOR': '5.6.7.8, 9.9.9.9',
        })
        self.assertEqual(client_ip.get_client_ip(request, ['1.2.3.0/24']), '5.6.7.8')
        self.assertEqual(client_ip.get_client_ip(request, []), '1.2.3.4')
        request.META['HTTP_X_FORWARDED_FOR'] = 'not-an-ip'
        self.assertEqual(client_ip.get_client_ip(request, ['1.2.3.0/24']), '1.2.3.4')
        request.META['REMOTE_ADDR'] = 'bad'
        self.assertEqual(client_ip.get_client_ip(request, []), '127.0.0.1')

    def test_email_html_sanitize(self):
        self.assertEqual(html_sanitize.sanitize_email_html(''), '')
        cleaned = html_sanitize.sanitize_email_html('<p>ok</p><script>alert(1)</script>')
        self.assertIn('<p>ok</p>', cleaned)
        self.assertNotIn('script', cleaned)

    def test_error_envelopes(self):
        flat = flatten_errors({'field': ['bad'], 'non_field_errors': ['wrong']})
        self.assertIn('field', flat)
        self.assertIn('wrong', flat)
        envelope = build_error_envelope(
            error_code='TEST', message='m', status_code=400, category='CLIENT', request_id='r1',
        )
        self.assertEqual(envelope['code'], 'TEST')
        self.assertEqual(envelope['request_id'], 'r1')
        exc = BusinessException(ErrorCodes.STOCK_INSUFFICIENT, detail='out')
        wrapped = exception_to_envelope(exc, request_id='r2', include_details=True, debug=True)
        self.assertEqual(wrapped['error_code'], 'STOCK_INSUFFICIENT')
        response = api_error_response(ErrorCodes.NOT_FOUND, detail='missing')
        self.assertEqual(response.status_code, 404)
        with self.assertRaises(BusinessException):
            raise_business(ErrorCodes.CONFLICT, detail='dup')
        handled = custom_exception_handler(
            DRFValidationError({'x': ['bad']}),
            {'view': None, 'request': SimpleNamespace(request_id='r3')},
        )
        self.assertEqual(handled.status_code, 400)
        self.assertEqual(handled.data['error_code'], 'VALIDATION_ERROR')
