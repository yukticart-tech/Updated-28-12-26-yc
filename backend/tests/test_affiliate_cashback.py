"""Public-API regression tests for affiliate postbacks, ledger, claims and withdrawals."""
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from dotenv import dotenv_values, load_dotenv
from pymongo import MongoClient

load_dotenv('/app/backend/.env')
BASE_URL = dotenv_values('/app/frontend/.env')['REACT_APP_BACKEND_URL'].rstrip('/')


@pytest.fixture(scope='module')
def ctx():
    db_client = MongoClient(os.environ['MONGO_URL'])
    db = db_client[os.environ['DB_NAME']]
    run = uuid.uuid4().hex[:10]
    state = {'db': db, 'run': run, 'txids': [], 'phones': [], 'sessions': [], 'slug': None}

    def login(phone):
        session = requests.Session()
        response = session.post(BASE_URL + '/api/auth/otp/request', json={'phone': phone}, timeout=60)
        assert response.status_code == 200
        verified = session.post(BASE_URL + '/api/auth/otp/verify', json={'phone': phone, 'otp': response.json()['demo_otp']}, timeout=60)
        assert verified.status_code == 200
        session.headers['Authorization'] = 'Bearer ' + verified.json()['token']
        state['sessions'].append(session)
        return session, verified.json()['user']

    try:
        credentials = Path('/app/memory/test_credentials.md').read_text()
        assert '7000000042' in credentials
        admin, info = login('7000000042')
        if not info['is_admin'] or not info['profile_complete']:
            assert '9156968318' in credentials
            admin, info = login('9156968318')
            if not info['is_admin'] or not info['profile_complete']:
                pytest.skip('Neither documented admin is a completed admin')
        state['admin'] = admin
        for key in ('shopper', 'other'):
            while True:
                phone = '7' + str(int(uuid.uuid4().hex[:12], 16) % 1000000000).zfill(9)
                if not db.users.find_one({'phone': phone}):
                    break
            state['phones'].append(phone)
            session, _ = login(phone)
            # Verify clicks require completed sign-up before completing our own new account.
            incomplete = session.post(BASE_URL + '/api/clicks', json={'slug': 'test-' + run}, timeout=60)
            assert incomplete.status_code == 403 and 'sign-up' in incomplete.json()['detail']
            signup = session.post(BASE_URL + '/api/auth/signup', json={'name': 'TEST_' + run, 'email': 'TEST_' + run + '@example.com', 'age': 25, 'gender': 'Other'}, timeout=60)
            assert signup.status_code == 200 and signup.json()['profile_complete']
            state[key] = session
            state[key + '_phone'] = phone
        brand = admin.post(BASE_URL + '/api/admin/brands', json={'name': 'TEST_' + run, 'category': 'Other', 'gift_card_discount_pct': 0, 'cashback_pct': 0}, timeout=60)
        assert brand.status_code == 200, brand.text
        state['slug'] = brand.json()['slug']
        state['name'] = brand.json()['name']
        settings = {'network_name': 'test-' + run, 'tracking_url_template': BASE_URL + '/?campaign=TEST&sub=old#keep', 'sub_id_param': 'sub', 'user_cashback_percent': 25, 'max_cashback_cap': 40, 'is_active': True}
        configured = admin.put(BASE_URL + '/api/admin/brands/' + state['slug'] + '/affiliate', json=settings, timeout=60)
        assert configured.status_code == 200 and configured.json()['user_cashback_percent'] == 25
        state['settings'] = settings
        yield state
    finally:
        # Remove only records belonging to this run's generated identities and brand.
        phones = state['phones']
        for coll, field in [('users', 'phone'), ('sessions', 'phone'), ('otps', 'phone'), ('wallet_cashback', 'user_phone'), ('giftcard_orders', 'user_phone'), ('order_claims', 'user_phone'), ('wallet_transactions', 'user_id'), ('clicks', 'user_id')]:
            records = list(db[coll].find({field: {'$in': phones}}, {'_id': 1}))
            if records:
                db[coll].delete_many({'_id': {'$in': [r['_id'] for r in records]}})
        logs = list(db.postback_logs.find({'transaction_id': {'$in': state['txids']}}, {'_id': 1}))
        if logs:
            db.postback_logs.delete_many({'_id': {'$in': [r['_id'] for r in logs]}})
        if state['slug']:
            state['admin'].delete(BASE_URL + '/api/admin/brands/' + state['slug'], timeout=60)
            db.brands.delete_one({'slug': state['slug']})
        for session in state['sessions']:
            session.post(BASE_URL + '/api/auth/logout', timeout=60)
        db_client.close()


def call(ctx, who, method, path, **kwargs):
    return getattr(ctx[who], method)(BASE_URL + '/api' + path, timeout=60, **kwargs)


def click(ctx, who='shopper'):
    response = call(ctx, who, 'post', '/clicks', json={'slug': ctx['slug']})
    assert response.status_code == 200, response.text
    return response.json()


def postback(ctx, click_id, status='confirmed', commission=100, txid=None, method='post', secret=True):
    txid = txid or 'TEST_' + uuid.uuid4().hex
    ctx['txids'].append(txid)
    payload = {'click_id': click_id, 'transaction_id': txid, 'order_amount': 500, 'commission_amount': commission, 'status': status}
    headers = {'X-Postback-Secret': os.environ['POSTBACK_SECRET']} if secret else {}
    return requests.request(method, BASE_URL + '/api/postback/' + ctx['settings']['network_name'], headers=headers, timeout=60, **({'params': payload} if method == 'get' else {'json': payload}))


def test_click_storage_and_public_catalog(ctx):
    data = click(ctx)
    query = parse_qs(urlsplit(data['url']).query)
    assert query['sub'] == [data['click_id']] and query['campaign'] == ['TEST']
    assert urlsplit(data['url']).fragment == 'keep'
    saved = ctx['db'].clicks.find_one({'click_id': data['click_id']})
    assert saved['user_id'] == ctx['shopper_phone'] and saved['status'] == 'clicked'
    assert saved['network_name'] == ctx['settings']['network_name'] and saved['timestamp'] == data['timestamp']
    catalog = requests.get(BASE_URL + '/api/catalog', timeout=60)
    assert catalog.status_code == 200
    brand = next(b for b in catalog.json()['brands'] if b['slug'] == ctx['slug'])
    assert not {'affiliate', 'tracking_url_template', 'trackier_url', '_id'} & brand.keys()
    anonymous = requests.post(BASE_URL + '/api/clicks', json={'slug': ctx['slug']}, timeout=60)
    assert anonymous.status_code == 401 and anonymous.json()['detail'] == 'Sign in required'


def test_postback_secret_and_redacted_logs(ctx):
    cid = click(ctx)['click_id']
    for secret in (None, 'TEST_wrong_secret'):
        txid = 'TEST_' + uuid.uuid4().hex
        ctx['txids'].append(txid)
        payload = {'click_id': cid, 'transaction_id': txid, 'secret': secret}
        response = requests.post(BASE_URL + '/api/postback/' + ctx['settings']['network_name'], json=payload, timeout=60)
        assert response.status_code == 401 and response.json()['detail'] == 'Invalid postback secret'
    txid = 'TEST_' + uuid.uuid4().hex
    ctx['txids'].append(txid)
    response = requests.get(BASE_URL + '/api/postback/' + ctx['settings']['network_name'], params={'click_id': cid, 'transaction_id': txid, 'order_amount': 500, 'commission_amount': 100, 'status': 'pending', 'secret': os.environ['POSTBACK_SECRET']}, timeout=60)
    assert response.status_code == 200 and response.json()['cashback_amount'] == 25
    logs = call(ctx, 'admin', 'get', '/admin/postback-logs').json()
    log = next(row for row in logs if row['transaction_id'] == txid)
    assert '[REDACTED]' in log['raw_payload'] and os.environ['POSTBACK_SECRET'] not in log['raw_payload']
    assert log['authorized'] and log['processing_status'] == 'processed'


def test_unknown_click_network_and_validation(ctx):
    missing = postback(ctx, 'TEST_missing')
    assert missing.status_code == 404 and 'Click not found' in missing.json()['detail']
    cid = click(ctx)['click_id']
    txid = 'TEST_' + uuid.uuid4().hex
    ctx['txids'].append(txid)
    unknown = requests.get(BASE_URL + '/api/postback/test-unknown-' + ctx['run'], headers={'X-Postback-Secret': os.environ['POSTBACK_SECRET']}, params={'click_id': cid, 'transaction_id': txid, 'order_amount': 10, 'commission_amount': 1, 'status': 'confirmed'}, timeout=60)
    assert unknown.status_code == 404 and 'Click not found' in unknown.json()['detail']
    invalid = postback(ctx, cid, commission=-1)
    assert invalid.status_code == 422 and isinstance(invalid.json()['detail'], list)


def test_idempotency_status_updates_and_cap(ctx):
    cid = click(ctx)['click_id']
    first = postback(ctx, cid, status='pending', commission=300)
    assert first.status_code == 200 and first.json()['cashback_amount'] == 40 and not first.json()['idempotent']
    txid = first.json()['transaction_id']
    original = ctx['db'].wallet_transactions.find_one({'transaction_id': txid})
    for status in ('pending', 'confirmed', 'rejected', 'confirmed'):
        response = postback(ctx, cid, status=status, commission=300, txid=txid)
        assert response.status_code == 200 and response.json()['status'] == status and response.json()['idempotent']
        saved = ctx['db'].wallet_transactions.find_one({'transaction_id': txid})
        assert saved['id'] == original['id'] and saved['status'] == status
    assert ctx['db'].wallet_transactions.count_documents({'transaction_id': txid}) == 1
    conflict = postback(ctx, click(ctx, 'other')['click_id'], txid=txid)
    assert conflict.status_code == 409 and 'another click' in conflict.json()['detail']


def test_wallet_uses_ledger_not_legacy(ctx):
    wallet = call(ctx, 'shopper', 'get', '/wallet')
    assert wallet.status_code == 200
    data = wallet.json()
    rows = list(ctx['db'].wallet_transactions.find({'user_id': ctx['shopper_phone'], 'type': 'cashback'}))
    expected_pending = sum(r['amount'] for r in rows if r['status'] == 'pending')
    expected_confirmed = sum(r['amount'] for r in rows if r['status'] == 'confirmed')
    assert data['pending_total'] == expected_pending and data['confirmed_total'] == expected_confirmed
    assert {r['id'] for r in data['cashback']} == {r['id'] for r in rows}
    assert ctx['db'].wallet_cashback.count_documents({'user_phone': ctx['shopper_phone']}) == 2
    assert '_id' not in wallet.text


def test_withdrawal_validation_and_reservation(ctx):
    before = call(ctx, 'shopper', 'get', '/wallet').json()['confirmed_total']
    for body in ({'amount': 9.99, 'upi_id': 'test@okaxis'}, {'amount': 10, 'upi_id': 'invalid'}, {'amount': before + 1, 'upi_id': 'test@okaxis'}):
        response = call(ctx, 'shopper', 'post', '/wallet/withdraw', json=body)
        assert response.status_code in (400, 422) and 'detail' in response.json()
    response = call(ctx, 'shopper', 'post', '/wallet/withdraw', json={'amount': 10, 'upi_id': 'test@okaxis'})
    assert response.status_code == 200 and response.json()['status'] == 'requested'
    ctx['withdrawal'] = response.json()['id']
    wallet = call(ctx, 'shopper', 'get', '/wallet').json()
    assert wallet['confirmed_total'] == before - 10
    assert next(r for r in wallet['withdrawals'] if r['id'] == ctx['withdrawal'])['amount'] == 10


def test_withdrawal_admin_transitions(ctx):
    wid = ctx['withdrawal']
    path = '/admin/withdrawals/' + wid
    early = call(ctx, 'admin', 'post', path + '/mark-paid', json={'utr': 'TEST123456'})
    assert early.status_code == 409 and 'requested' in early.json()['detail']
    approved = call(ctx, 'admin', 'post', path + '/approve')
    assert approved.status_code == 200 and approved.json()['status'] == 'approved'
    no_utr = call(ctx, 'admin', 'post', path + '/mark-paid', json={})
    assert no_utr.status_code == 422 and 'UTR' in no_utr.json()['detail']
    paid = call(ctx, 'admin', 'post', path + '/mark-paid', json={'utr': 'TEST123456'})
    assert paid.status_code == 200 and paid.json()['utr'] == 'TEST123456'
    wallet = call(ctx, 'shopper', 'get', '/wallet').json()
    assert wallet['withdrawn_total'] == 10
    repeated = call(ctx, 'admin', 'post', path + '/reject')
    assert repeated.status_code == 409 and 'paid' in repeated.json()['detail']


def test_reject_releases_reserved_balance(ctx):
    before = call(ctx, 'shopper', 'get', '/wallet').json()['confirmed_total']
    withdrawal = call(ctx, 'shopper', 'post', '/wallet/withdraw', json={'amount': 10, 'upi_id': 'test@okaxis'}).json()
    rejected = call(ctx, 'admin', 'post', '/admin/withdrawals/' + withdrawal['id'] + '/reject')
    assert rejected.status_code == 200 and rejected.json()['status'] == 'rejected'
    wallet = call(ctx, 'shopper', 'get', '/wallet').json()
    assert wallet['confirmed_total'] == before and wallet['withdrawn_total'] == 10


def test_claim_latest_click_and_lookback(ctx):
    recent = click(ctx)['click_id']
    old = click(ctx)['click_id']
    ctx['db'].clicks.update_one({'click_id': old}, {'$set': {'timestamp': (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()}})
    payload = {'store': ctx['name'], 'order_id': 'TEST_' + ctx['run'], 'amount': 100}
    claim = call(ctx, 'shopper', 'post', '/wallet/order-claims', json=payload)
    assert claim.status_code == 200 and claim.json()['matched_click_id'] == recent
    ctx['claim'] = claim.json()
    other_click = click(ctx, 'other')['click_id']
    own_click_ids = [r['click_id'] for r in ctx['db'].clicks.find({'user_id': ctx['other_phone'], 'brand_slug': ctx['slug']})]
    ctx['db'].clicks.update_many({'click_id': {'$in': own_click_ids}}, {'$set': {'timestamp': (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()}})
    unmatched = call(ctx, 'other', 'post', '/wallet/order-claims', json={**payload, 'order_id': 'TEST_OLD_' + ctx['run']})
    assert unmatched.status_code == 200 and not unmatched.json()['click_matched'] and unmatched.json()['matched_click_id'] is None


def test_duplicate_claim_no_cross_user_id_in_create(ctx):
    response = call(ctx, 'other', 'post', '/wallet/order-claims', json={'store': ctx['name'], 'order_id': ctx['claim']['order_id'].lower(), 'amount': 100})
    assert response.status_code == 200 and response.json()['is_duplicate']
    assert 'duplicate_claim_id' not in response.json()
    ctx['duplicate'] = response.json()


def test_duplicate_claim_no_cross_user_id_in_wallet(ctx):
    response = call(ctx, 'other', 'get', '/wallet')
    assert response.status_code == 200
    claim = next(c for c in response.json()['order_claims'] if c['id'] == ctx['duplicate']['id'])
    assert claim.get('duplicate_claim_id') != ctx['claim']['id'], 'Wallet exposes the original claim ID owned by another user'
    assert 'duplicate_claim_id' not in claim, 'Wallet leaks another user claim ID: duplicate_claim_id'


def test_admin_lists_and_claim_actions(ctx):
    for path, key, value in [('/admin/clicks', 'brand_slug', ctx['slug']), ('/admin/order-claims', 'id', ctx['claim']['id']), ('/admin/withdrawals', 'id', ctx['withdrawal'])]:
        response = call(ctx, 'admin', 'get', path)
        assert response.status_code == 200 and any(r[key] == value for r in response.json())
        assert '_id"' not in response.text.replace('click_id"', '').replace('user_id"', '').replace('transaction_id"', '').replace('order_id"', '').replace('matched_click_id"', '').replace('duplicate_claim_id"', '').replace('upi_id"', '')
    approved = call(ctx, 'admin', 'post', '/admin/order-claims/' + ctx['claim']['id'] + '/approve')
    assert approved.status_code == 200 and approved.json()['status'] == 'Approved'
    repeated = call(ctx, 'admin', 'post', '/admin/order-claims/' + ctx['claim']['id'] + '/reject')
    assert repeated.status_code == 409 and 'already reviewed' in repeated.json()['detail']


def test_admin_endpoints_deny_shopper(ctx):
    endpoints = [('get', '/admin/brands/' + ctx['slug'] + '/affiliate', {}), ('put', '/admin/brands/' + ctx['slug'] + '/affiliate', {'json': ctx['settings']}), ('get', '/admin/clicks', {}), ('get', '/admin/postback-logs', {}), ('get', '/admin/order-claims', {}), ('get', '/admin/withdrawals', {}), ('post', '/admin/withdrawals/' + ctx['withdrawal'] + '/approve', {}), ('post', '/admin/order-claims/' + ctx['claim']['id'] + '/approve', {})]
    for method, path, kwargs in endpoints:
        response = call(ctx, 'shopper', method, path, **kwargs)
        assert response.status_code == 403 and response.json()['detail'] == 'Admin only'


def test_malformed_postback_returns_validation_error(ctx):
    response = requests.post(BASE_URL + '/api/postback/' + ctx['settings']['network_name'], data='{"broken":', headers={'Content-Type': 'application/json', 'X-Postback-Secret': os.environ['POSTBACK_SECRET']}, timeout=60)
    assert response.status_code in (400, 422), f'Malformed JSON returned {response.status_code}: {response.text}'