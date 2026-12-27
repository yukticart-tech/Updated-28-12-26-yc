# Manual gift-card API lifecycle, isolation, validation, concurrency and cleanup regression.
import concurrent.futures
import json
import os
import re
import secrets
import sys
import uuid
from pathlib import Path

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/frontend/.env')
load_dotenv('/app/backend/.env')
BASE_URL = os.environ['REACT_APP_BACKEND_URL'].rstrip('/')
ADMIN_PHONE = re.search(r'Admin phone\s*=\s*(\d+)', Path('/app/memory/test_credentials.md').read_text()).group(1)
MANIFEST = Path('/tmp/manual_giftcard_ui_context.json')


def call(method, path, token=None, **kwargs):
    return requests.request(method, BASE_URL + '/api' + path,
        headers={'Authorization': f'Bearer {token}'} if token else {}, timeout=60, **kwargs)


def login(phone):
    r = call('POST', '/auth/otp/request', json={'phone': phone})
    assert r.status_code == 200, r.text
    r = call('POST', '/auth/otp/verify', json={'phone': phone, 'otp': r.json()['demo_otp']})
    assert r.status_code == 200, r.text
    return r.json()


def setup():
    client = MongoClient(os.environ['MONGO_URL'])
    db = client[os.environ['DB_NAME']]
    c = {'db': db, 'client': client, 'users': [], 'tokens': [], 'orders': [], 'legacy_ids': [],
         'legacy_before': list(db.giftcard_orders.distinct('_id', {'order_id': {'$exists': False}}))}
    admin = login(ADMIN_PHONE)
    c['admin'] = admin['token']
    c['tokens'].append(admin['token'])
    if not admin['user'].get('is_admin') or not admin['user'].get('profile_complete'):
        pytest.skip('Documented admin is not a completed admin')
    for i in range(2):
        while True:
            phone = '8' + ''.join(str(secrets.randbelow(10)) for _ in range(9))
            if not db.users.find_one({'phone': phone}):
                break
        a = login(phone)
        a.update({'phone': phone, 'uid': a['user']['user_id'], 'email': f'TEST_gc_{uuid.uuid4().hex}@example.com'})
        c['users'].append(a)
        c['tokens'].append(a['token'])
        if i == 0:
            r = call('POST', '/gift-cards/orders', a['token'], json={'brand_slug': 'myntra', 'denomination': 1000})
            c['incomplete_status'] = r.status_code
            c['incomplete_body'] = r.json()
        r = call('POST', '/auth/signup', a['token'], json={'name': f'TEST_Giftcard_{i}', 'email': a['email'], 'age': 25, 'gender': 'Other'})
        assert r.status_code == 200, r.text
    c['brand'] = db.brands.find_one({'active': True, 'deleted': {'$ne': True}, 'denoms.0': {'$exists': True}}, {'_id': 0})
    assert c['brand'], 'No active brand with denominations'
    return c


def enable(c, enabled=True):
    r = call('PATCH', '/admin/gift-cards/settings', c['admin'], json={'manual_enabled': enabled})
    assert r.status_code == 200 and r.json()['manual_enabled'] == enabled, r.text
    return r.json()


def order(c, owner=0):
    enable(c)
    r = call('POST', '/gift-cards/orders', c['users'][owner]['token'], json={
        'brand_slug': c['brand']['slug'], 'denomination': c['brand']['denoms'][0], 'quantity': 1,
        'payable_amount': 1, 'discount_percent': 100, 'user_id': 'YC-FAKEID', 'fulfillment_mode': 'pinelabs_api'})
    assert r.status_code == 200, r.text
    c['orders'].append(r.json()['order_id'])
    return r.json()


def submit(c, o, owner=0, utr=None):
    return call('POST', f"/gift-cards/orders/{o['order_id']}/submit-payment", c['users'][owner]['token'],
                json={'delivery_email': c['users'][owner]['email'], 'payment_utr': utr or ''.join(str(secrets.randbelow(10)) for _ in range(12))})


def patch(c, o, **fields):
    return call('PATCH', '/admin/gift-cards/orders/' + o['order_id'], c['admin'], json=fields)


def cleanup(c):
    enable(c, False)
    for token in c['tokens']:
        call('POST', '/auth/logout', token)
    db = c['db']
    for oid in c['orders']:
        db.gift_card_orders.delete_one({'order_id': oid})
    for lid in c['legacy_ids']:
        db.giftcard_orders.delete_one({'_id': lid})
    for a in c['users']:
        # Records belong exclusively to newly generated, database-prechecked accounts.
        for name in ('wallet_cashback', 'wallet_selections'):
            ids = [x['_id'] for x in db[name].find({'user_phone': a['phone']}, {'_id': 1})]
            for rid in ids:
                db[name].delete_one({'_id': rid})
        for row in db.gift_card_orders.find({'user_id': a['uid']}, {'_id': 1}):
            db.gift_card_orders.delete_one({'_id': row['_id']})
        for row in db.sessions.find({'phone': a['phone']}, {'_id': 1}):
            db.sessions.delete_one({'_id': row['_id']})
        db.otps.delete_one({'phone': a['phone']})
        db.users.delete_one({'phone': a['phone'], 'user_id': a['uid']})
    assert all(db.giftcard_orders.find_one({'_id': lid}) for lid in c['legacy_before']), 'Pre-existing legacy order removed'
    assert call('GET', '/gift-cards/config').json()['enabled'] is False
    c['client'].close()


@pytest.fixture(scope='module')
def ctx():
    c = setup()
    try:
        yield c
    finally:
        cleanup(c)


def test_default_off_and_toggle(ctx):
    r = call('GET', '/gift-cards/config')
    assert r.json() == {'enabled': False, 'manual_upi_id': '', 'manual_upi_name': ''}
    r = call('POST', '/gift-cards/orders', ctx['users'][0]['token'], json={'brand_slug': ctx['brand']['slug'], 'denomination': ctx['brand']['denoms'][0]})
    assert r.status_code == 409 and 'coming soon' in r.json()['detail']
    settings = enable(ctx)
    assert settings['manual_upi_id'] == '9156968318-3@ybl'
    assert settings['manual_upi_name'] == 'Soham Balkrushna Morankar'
    assert call('GET', '/gift-cards/config').json()['manual_upi_id'] == settings['manual_upi_id']


def test_auth_profile_and_admin_restrictions(ctx):
    assert ctx['incomplete_status'] == 403 and 'sign-up' in ctx['incomplete_body']['detail']
    r = call('POST', '/gift-cards/orders', json={'brand_slug': ctx['brand']['slug'], 'denomination': ctx['brand']['denoms'][0]})
    assert r.status_code == 401 and r.json()['detail'] == 'Sign in required'
    for path in ('/gift-cards/orders/me', '/wallet', '/admin/gift-cards/settings', '/admin/gift-cards/orders'):
        r = call('GET', path)
        assert r.status_code == 401 and 'detail' in r.json()
    for method, path, body in [('GET', '/admin/gift-cards/orders', None), ('GET', '/admin/gift-cards/settings', None),
                              ('PATCH', '/admin/gift-cards/settings', {'manual_enabled': True}),
                              ('PATCH', '/admin/gift-cards/orders/YCGC-AAAAAA', {'payment_status': 'verified'})]:
        r = call(method, path, ctx['users'][0]['token'], **({'json': body} if body else {}))
        assert r.status_code == 403 and r.json()['detail'] == 'Admin only'


def test_server_pricing_schema_and_persistence(ctx):
    a = order(ctx)
    b = order(ctx)
    assert a['order_id'] != b['order_id'] and re.fullmatch(r'YCGC-[A-Z2-9]{6}', a['order_id'])
    assert a['user_id'] == ctx['users'][0]['uid'] and a['quantity'] == 1
    assert a['discount_percent'] == ctx['brand']['gift_card_discount_pct']
    assert a['payable_amount'] == round(a['denomination'] * (1-a['discount_percent']/100), 2)
    assert (a['fulfillment_mode'], a['payment_status'], a['fulfillment_status']) == ('manual', 'awaiting_payment', 'pending')
    assert a['provider_ref_id'] is None and a['delivered_at'] is None and a['payment_utr'] is None
    saved = call('GET', '/gift-cards/orders/me', ctx['users'][0]['token']).json()
    assert next(x for x in saved if x['order_id'] == a['order_id']) == a
    assert '_id' not in a


def test_creation_validation(ctx):
    base = {'brand_slug': ctx['brand']['slug'], 'denomination': ctx['brand']['denoms'][0]}
    for body, status in [({**base, 'quantity': 2}, 422), ({**base, 'quantity': 0}, 422),
                         ({**base, 'denomination': 99999}, 400), ({**base, 'brand_slug': 'test-missing-brand'}, 404)]:
        r = call('POST', '/gift-cards/orders', ctx['users'][0]['token'], json=body)
        assert r.status_code == status and 'detail' in r.json(), r.text


def test_payment_validation_ownership_and_replay(ctx):
    o = order(ctx)
    path = '/gift-cards/orders/' + o['order_id'] + '/submit-payment'
    for email, utr in [('invalid', '123456789012'), ('valid@example.com', '123'), ('valid@example.com', 'ABCDEFGHIJKL')]:
        r = call('POST', path, ctx['users'][0]['token'], json={'delivery_email': email, 'payment_utr': utr})
        assert r.status_code == 422 and 'detail' in r.json()
    r = submit(ctx, o, 1)
    assert r.status_code == 404 and r.json()['detail'] == 'Gift card order not found'
    r = submit(ctx, o)
    assert r.status_code == 200 and r.json()['payment_status'] == 'pending_verification'
    assert r.json()['delivery_email'] == ctx['users'][0]['email'].lower()
    r = submit(ctx, o)
    assert r.status_code == 409 and 'already' in r.json()['detail']


def test_concurrent_utr_uniqueness_across_users(ctx):
    a, b = order(ctx), order(ctx, 1)
    utr = ''.join(str(secrets.randbelow(10)) for _ in range(12))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(submit, ctx, o, owner, utr) for o, owner in [(a, 0), (b, 1)]]
        results = [f.result() for f in futures]
    assert sorted(r.status_code for r in results) == [200, 409]
    assert ctx['db'].gift_card_orders.count_documents({'payment_utr': utr}) == 1
    failed = next(r for r in results if r.status_code == 409)
    assert 'already submitted' in failed.json()['detail']


def test_wallet_me_user360_isolation_legacy_preserved(ctx):
    a, b = order(ctx), order(ctx, 1)
    lid = ctx['db'].giftcard_orders.insert_one({'id': 'TEST_' + uuid.uuid4().hex, 'user_phone': ctx['users'][0]['phone'],
        'user_id': ctx['users'][0]['uid'], 'preview': True, 'brand': 'TEST_Legacy'}).inserted_id
    ctx['legacy_ids'].append(lid)
    for owner, expected, forbidden in [(0, a, b), (1, b, a)]:
        token = ctx['users'][owner]['token']
        me = call('GET', '/gift-cards/orders/me', token).json()
        wallet = call('GET', '/wallet', token).json()['giftcard_orders']
        detail = call('GET', '/admin/users/' + ctx['users'][owner]['uid'], ctx['admin']).json()['gift_card_orders']
        for rows in (me, wallet, detail):
            assert expected['order_id'] in [x['order_id'] for x in rows]
            assert forbidden['order_id'] not in [x['order_id'] for x in rows]
            assert all(x['user_id'] == ctx['users'][owner]['uid'] and '_id' not in x and not x.get('preview') for x in rows)
    assert ctx['db'].giftcard_orders.find_one({'_id': lid})['preview'] is True


def test_admin_filters(ctx):
    o = order(ctx)
    assert submit(ctx, o).status_code == 200
    for params in ({'payment_status': 'pending_verification'}, {'fulfillment_status': 'pending'}, {'user_id': o['user_id']}):
        r = call('GET', '/admin/gift-cards/orders', ctx['admin'], params=params)
        assert r.status_code == 200 and o['order_id'] in [x['order_id'] for x in r.json()]
        assert all(all(x[k] == v for k, v in params.items()) and '_id' not in x for x in r.json())
    r = call('GET', '/admin/gift-cards/orders', ctx['admin'], params={'payment_status': 'unknown'})
    assert r.status_code == 422 and r.json()['detail'] == 'Unknown payment status'


def test_admin_reject_resubmit_verify_deliver_and_notes(ctx):
    o = order(ctx)
    r = patch(ctx, o, fulfillment_status='delivered')
    assert r.status_code == 409 and 'Verify' in r.json()['detail']
    assert submit(ctx, o).status_code == 200
    r = patch(ctx, o, payment_status='rejected', admin_notes='TEST_Check payment')
    assert r.status_code == 200 and r.json()['payment_status'] == 'rejected'
    assert submit(ctx, o).status_code == 200
    r = patch(ctx, o, payment_status='verified', admin_notes='TEST_Verified')
    assert r.status_code == 200 and r.json()['payment_status'] == 'verified'
    r = patch(ctx, o, payment_status='verified')
    assert r.status_code == 409 and 'pending verification' in r.json()['detail']
    r = patch(ctx, o, fulfillment_status='delivered')
    assert r.status_code == 200 and r.json()['fulfillment_status'] == 'delivered' and r.json()['delivered_at']
    rows = call('GET', '/gift-cards/orders/me', ctx['users'][0]['token']).json()
    saved = next(x for x in rows if x['order_id'] == o['order_id'])
    assert saved['admin_notes'] == 'TEST_Verified' and saved['delivered_at'] == r.json()['delivered_at']


def delivered(ctx):
    o = order(ctx)
    assert submit(ctx, o).status_code == 200
    assert patch(ctx, o, payment_status='verified').status_code == 200
    r = patch(ctx, o, fulfillment_status='delivered')
    assert r.status_code == 200
    return r.json()


def test_repeated_delivery_conflicts(ctx):
    o = delivered(ctx)
    r = patch(ctx, o, fulfillment_status='delivered')
    assert r.status_code == 409, f'Repeated delivery should conflict, got {r.status_code}: {r.text}'


def test_delivered_cannot_revert_to_pending(ctx):
    o = delivered(ctx)
    r = patch(ctx, o, fulfillment_status='pending')
    assert r.status_code == 409, f'Delivered order reverted: {r.status_code}: {r.text}'


def test_null_status_rejected_without_corruption(ctx):
    o = order(ctx)
    r = patch(ctx, o, fulfillment_status=None)
    saved = ctx['db'].gift_card_orders.find_one({'order_id': o['order_id']})
    assert r.status_code in (400, 422) and saved['fulfillment_status'] == 'pending', f'Null status response={r.status_code}; stored={saved["fulfillment_status"]}'


def test_save_interest_payload_used_by_ui(ctx):
    r = call('POST', '/wallet/selections', ctx['users'][0]['token'], json={
        'brand': ctx['brand']['name'], 'face_value': ctx['brand']['denoms'][0],
        'acknowledge_giftcard': True, 'policy_version': 'test'})
    assert r.status_code == 200, f'BuyModal saveInterest payload fails: {r.status_code}: {r.text}'
    assert r.json()['brand'] == ctx['brand']['name']


if __name__ == '__main__':
    if sys.argv[1] == 'prepare-ui':
        c = setup()
        enable(c, False)
        # Serialize private fixture context locally; never emit tokens into tool logs.
        data = {k: v for k, v in c.items() if k not in ('db', 'client', 'legacy_before', 'legacy_ids')}
        data['legacy_before'] = [str(x) for x in c['legacy_before']]
        data['legacy_ids'] = []
        MANIFEST.write_text(json.dumps(data))
        MANIFEST.chmod(0o600)
        print(json.dumps({'phones': [a['phone'] for a in c['users']], 'brand_slug': c['brand']['slug']}))
        c['client'].close()
    elif sys.argv[1] == 'cleanup-ui':
        from bson import ObjectId
        c = json.loads(MANIFEST.read_text())
        c['client'] = MongoClient(os.environ['MONGO_URL'])
        c['db'] = c['client'][os.environ['DB_NAME']]
        c['legacy_before'] = [ObjectId(x) for x in c['legacy_before']]
        cleanup(c)
        MANIFEST.unlink()
        print('PASS: exact disposable users/orders/sessions removed; legacy records preserved; manual_enabled=false')