# Focused permanent-user-ID and Super Admin User-360 public API regression.
import os
import re
import secrets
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


def call(method, path, token=None, **kwargs):
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    return requests.request(method, BASE_URL + '/api' + path, headers=headers, timeout=60, **kwargs)


def login(phone):
    r = call('POST', '/auth/otp/request', json={'phone': phone})
    assert r.status_code == 200, r.text
    r = call('POST', '/auth/otp/verify', json={'phone': phone, 'otp': r.json()['demo_otp']})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope='module')
def ctx():
    client = MongoClient(os.environ['MONGO_URL'])
    db = client[os.environ['DB_NAME']]
    state = {'db': db, 'users': [], 'tokens': [], 'slug': 'test-user360-' + uuid.uuid4().hex[:10], 'txids': []}
    try:
        admin = login(ADMIN_PHONE)
        state['admin'] = admin['token']
        state['tokens'].append(admin['token'])
        if not admin['user'].get('is_super_admin'):
            pytest.skip('Documented admin does not have Super Admin access')
        for i in range(2):
            while True:
                phone = '8' + ''.join(str(secrets.randbelow(10)) for _ in range(9))
                if not db.users.find_one({'phone': phone}):
                    break
            account = login(phone)
            state['tokens'].append(account['token'])
            doc = db.users.find_one({'phone': phone})
            account.update({'phone': phone, '_id': doc['_id'], 'email': f'TEST_{uuid.uuid4().hex}@example.com'})
            state['users'].append(account)
            assert re.fullmatch(r'YC-[A-HJ-NP-Z2-9]{6}', account['user']['user_id'])
            assert account['user']['profile_complete'] is False
            r = call('POST', '/auth/signup', account['token'], json={
                'name': f'TEST_User360_{i}', 'email': account['email'], 'age': 25, 'gender': 'Other', 'user_id': 'YC-AAAAAA'})
            assert r.status_code == 200, r.text
            assert r.json()['user_id'] == account['user']['user_id']
        yield state
    finally:
        for token in state['tokens']:
            call('POST', '/auth/logout', token)
        for account in state['users']:
            phone, uid = account['phone'], account['user']['user_id']
            for col in ('clicks', 'wallet_transactions', 'order_claims', 'reviews'):
                db[col].delete_many({'user_id': uid})
            for col in ('wallet_cashback', 'wallet_selections', 'giftcard_orders'):
                db[col].delete_many({'user_phone': phone})
            db.gift_card_orders.delete_many({'user_id': uid})
            db.otps.delete_one({'phone': phone})
            db.users.delete_one({'_id': account['_id']})
        db.brands.delete_one({'slug': state['slug']})
        for txid in state['txids']:
            db.postback_logs.delete_many({'transaction_id': txid})
        client.close()


def test_all_users_have_unique_indexed_ids(ctx):
    users = list(ctx['db'].users.find({}, {'user_id': 1}))
    ids = [u.get('user_id') for u in users]
    assert all(re.fullmatch(r'YC-[A-HJ-NP-Z2-9]{6}', uid or '') for uid in ids)
    assert len(ids) == len(set(ids))
    indexes = ctx['db'].users.index_information()
    assert any(v['key'] == [('user_id', 1)] and v.get('unique') for v in indexes.values())


def test_id_immutable_through_profile_and_relogin(ctx):
    a = ctx['users'][0]
    uid = a['user']['user_id']
    r = call('PUT', '/profile', a['token'], json={'city': 'TEST_Pune', 'user_id': 'YC-BBBBBB'})
    assert r.status_code == 200 and r.json()['user_id'] == uid
    r = call('GET', '/auth/me', a['token'])
    assert r.json()['city'] == 'TEST_Pune' and r.json()['user_id'] == uid
    assert call('POST', '/auth/logout', a['token']).json() == {'ok': True}
    assert call('GET', '/auth/me', a['token']).status_code == 401
    new = login(a['phone'])
    a['token'] = new['token']
    ctx['tokens'].append(new['token'])
    assert new['user']['user_id'] == uid and new['user']['profile_complete'] is True
    assert ctx['db'].users.find_one({'_id': a['_id']})['user_id'] == uid


def test_access_restrictions(ctx):
    uid = ctx['users'][0]['user']['user_id']
    for path in ('/admin/users?q=YC-', '/admin/users/' + uid):
        assert call('GET', path).status_code == 401
        r = call('GET', path, ctx['users'][0]['token'])
        assert r.status_code == 403 and r.json()['detail'] == 'Super admin only'


def test_search_requires_explicit_filter(ctx):
    for params in ({}, {'q': '  '}, {'phone': ' ', 'email': ' '}):
        r = call('GET', '/admin/users', ctx['admin'], params=params)
        assert r.status_code == 400 and 'search' in r.json()['detail']


def test_search_all_filters_and_case_insensitive_email(ctx):
    a = ctx['users'][0]
    uid = a['user']['user_id']
    for params in ({'q': uid.lower()}, {'q': a['phone']}, {'q': a['email'].upper()},
                   {'user_id': uid.lower()}, {'phone': a['phone']}, {'email': a['email'].upper()}):
        r = call('GET', '/admin/users', ctx['admin'], params=params)
        assert r.status_code == 200, r.text
        assert len(r.json()) == 1 and r.json()[0]['user_id'] == uid
        assert r.json()[0]['phone'] == a['phone'] and r.json()[0]['profile_complete'] is True
        assert '_id' not in r.json()[0]


def test_search_no_match_and_missing_detail(ctx):
    r = call('GET', '/admin/users', ctx['admin'], params={'q': 'TEST_nonexistent_' + uuid.uuid4().hex})
    assert r.status_code == 200 and r.json() == []
    r = call('GET', '/admin/users/YC-NOT-VALID', ctx['admin'])
    assert r.status_code == 404 and r.json()['detail'] == 'User not found'


def test_new_click_claim_review_and_wallet_links(ctx):
    a = ctx['users'][0]
    uid = a['user']['user_id']
    # Only this run's disposable brand is created; no existing catalog settings change.
    ctx['db'].brands.insert_one({'slug': ctx['slug'], 'name': 'TEST_User360_Brand', 'active': True,
        'affiliate': {'network_name': 'test_user360', 'tracking_url_template': BASE_URL + '/?TEST_tracking=1',
                      'sub_id_param': 'click_id', 'user_cashback_percent': 50, 'is_active': True}})
    r = call('POST', '/clicks', a['token'], json={'slug': ctx['slug']})
    assert r.status_code == 200, r.text
    click = r.json()['click_id']
    ctx['click'] = click
    assert ctx['db'].clicks.find_one({'click_id': click})['user_id'] == uid
    txid = 'TEST_' + uuid.uuid4().hex
    ctx['txids'].append(txid)
    r = requests.post(BASE_URL + '/api/postback/test_user360', headers={'X-Postback-Secret': os.environ['POSTBACK_SECRET']},
        json={'click_id': click, 'transaction_id': txid, 'order_amount': 1000, 'commission_amount': 200, 'status': 'confirmed'}, timeout=60)
    assert r.status_code == 200 and r.json()['cashback_amount'] == 100, r.text
    assert ctx['db'].wallet_transactions.find_one({'transaction_id': txid})['user_id'] == uid
    r = call('POST', '/wallet/order-claims', a['token'], json={'store': 'TEST_User360_Brand', 'order_id': 'TEST_' + uuid.uuid4().hex, 'amount': 1000})
    assert r.status_code == 200 and r.json()['click_matched'] is True, r.text
    ctx['claim'] = r.json()['id']
    r = call('POST', '/reviews', a['token'], json={'name': 'TEST_User360', 'store': 'TEST_User360_Brand', 'rating': 5, 'comment': 'TEST_Review for User360 link verification'})
    assert r.status_code == 200 and r.json()['user_id'] == uid, r.text
    ctx['review'] = r.json()['id']
    for col, record_id in (('order_claims', ctx['claim']), ('reviews', ctx['review'])):
        doc = ctx['db'][col].find_one({'id': record_id})
        assert doc['user_id'] == uid and doc['user_phone'] == a['phone']


def test_detail_balances_records_and_isolation(ctx):
    a, other = ctx['users']
    uid = a['user']['user_id']
    # Supplemental ledger rows exercise pending/paid balances without any payout integration.
    for owner, amount, kind, status in ((uid, 17, 'cashback', 'pending'), (uid, 20, 'withdrawal', 'paid'),
                                         (other['user']['user_id'], 999, 'cashback', 'confirmed')):
        ctx['db'].wallet_transactions.insert_one({'id': 'TEST_' + uuid.uuid4().hex, 'user_id': owner,
            'type': kind, 'status': status, 'amount': amount, 'created_at': '2026-12-27T00:00:00+00:00'})
    r = call('POST', '/wallet/withdraw', a['token'], json={'amount': 10, 'upi_id': 'test_user360@okaxis'})
    assert r.status_code == 200 and r.json()['user_id'] == uid, r.text
    r = call('GET', '/admin/users/' + uid, ctx['admin'])
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d) == {'profile', 'balances', 'wallet_transactions', 'clicks', 'order_claims', 'withdrawal_requests', 'reviews', 'gift_card_orders'}
    assert d['profile']['user_id'] == uid and d['profile']['email'] == a['email']
    assert d['balances'] == {'pending': 17.0, 'confirmed': 70.0, 'withdrawn': 20.0}
    assert len(d['withdrawal_requests']) == 2
    assert any(x['click_id'] == ctx['click'] for x in d['clicks'])
    assert any(x['id'] == ctx['claim'] for x in d['order_claims'])
    assert any(x['id'] == ctx['review'] for x in d['reviews'])
    for field in ('wallet_transactions', 'clicks', 'order_claims', 'withdrawal_requests', 'reviews', 'gift_card_orders'):
        assert all(x['user_id'] == uid and '_id' not in x for x in d[field])
    assert '_id' not in d['profile']
    other_detail = call('GET', '/admin/users/' + other['user']['user_id'], ctx['admin']).json()
    assert other_detail['balances']['confirmed'] == 999
    assert other_detail['clicks'] == other_detail['order_claims'] == other_detail['reviews'] == other_detail['gift_card_orders'] == []