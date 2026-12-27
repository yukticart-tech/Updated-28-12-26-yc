# Focused section RBAC, private claim image, validation and persistence regression.
import base64
import json
import os
import re
import secrets
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/frontend/.env')
load_dotenv('/app/backend/.env')
BASE = os.environ['REACT_APP_BACKEND_URL'].rstrip('/')
PHONE = re.search(r'Admin phone\s*=\s*(\d+)', Path('/app/memory/test_credentials.md').read_text()).group(1)
SECTIONS = ['users', 'brands', 'clicks', 'postbacks', 'claims', 'withdrawals', 'gift_cards', 'content', 'reviews', 'permissions']
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aX1sAAAAASUVORK5CYII=')
STATE = Path('/tmp/claims_rbac_browser.json')

def call(method, path, token=None, **kw):
    return requests.request(method, BASE + '/api' + path, headers={'Authorization': 'Bearer ' + token} if token else {}, timeout=90, **kw)

def login(phone):
    r = call('POST', '/auth/otp/request', json={'phone': phone})
    assert r.status_code == 200, r.text
    r = call('POST', '/auth/otp/verify', json={'phone': phone, 'otp': r.json()['demo_otp']})
    assert r.status_code == 200, r.text
    return r.json()

def grant(s, permissions, identifier=None):
    r = call('PUT', '/admin/permissions', s['admin'], json={'identifier': identifier or s['users'][0]['user']['user_id'], 'permissions': permissions})
    assert r.status_code == 200, r.text
    return r.json()

def setup():
    db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    s = {'users': [], 'slug': 'test-rbac-' + uuid.uuid4().hex[:12], 'claims': [], 'clicks': [], 'tokens': []}
    admin = login(PHONE)
    s['admin'] = admin['token']; s['tokens'].append(admin['token'])
    for i in range(2):
        while True:
            phone = '8' + ''.join(str(secrets.randbelow(10)) for _ in range(9))
            if not db.users.find_one({'phone': phone}): break
        a = login(phone); a['phone'] = phone; a['email'] = 'TEST_' + uuid.uuid4().hex + '@example.com'
        s['users'].append(a); s['tokens'].append(a['token'])
        r = call('POST', '/auth/signup', a['token'], json={'name': 'TEST_RBAC_' + str(i), 'email': a['email'], 'age': 25, 'gender': 'Other'})
        assert r.status_code == 200, r.text
    r = call('POST', '/admin/brands', s['admin'], json={'name': s['slug'], 'category': 'Other', 'gift_card_discount_pct': 0, 'cashback_pct': 5})
    assert r.status_code == 200, r.text
    s['slug'] = r.json()['slug']
    call('PUT', '/admin/brands/' + s['slug'] + '/affiliate', s['admin'], json={'network_name': 'test_rbac', 'tracking_url_template': BASE + '/?TEST_tracking=1', 'user_cashback_percent': 50, 'is_active': True})
    for a in s['users']:
        r = call('POST', '/clicks', a['token'], json={'slug': s['slug']})
        assert r.status_code == 200, r.text
        s['clicks'].append(r.json()['click_id'])
    s['date'] = datetime.now(timezone.utc).date().isoformat()
    return s

def cleanup(s):
    db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    for token in s['tokens']: call('POST', '/auth/logout', token)
    for a in s['users']:
        uid, phone = a['user']['user_id'], a['phone']
        for col in ['role_permissions', 'clicks', 'order_claims', 'wallet_transactions', 'gift_card_orders']:
            db[col].delete_many({'user_id': uid})
        for col in ['wallet_cashback', 'wallet_selections', 'otps']:
            db[col].delete_many({'user_phone' if col != 'otps' else 'phone': phone})
        db.users.delete_one({'user_id': uid, 'phone': phone})
    db.brands.delete_one({'slug': s['slug']})

@pytest.fixture(scope='module')
def ctx():
    s = setup()
    try: yield s
    finally: cleanup(s)

def payload(s):
    return {'brand_slug': s['slug'], 'order_date': s['date'], 'click_id': s['clicks'][0], 'order_id': 'TEST_' + uuid.uuid4().hex, 'order_amount': '123.45', 'product_name': 'TEST_Product'}

def submit(s, data=None, content=PNG, mime='image/png'):
    r = call('POST', '/wallet/order-claims', s['users'][0]['token'], data=data or payload(s), files={'screenshot': ('TEST_order.png', content, mime)})
    if r.status_code == 200: s['claims'].append(r.json()['id'])
    return r

def test_super_and_defaults(ctx):
    me = call('GET', '/auth/me', ctx['admin']).json()
    assert me['role'] == 'super_admin' and set(me['admin_permissions'].values()) == {'edit'}
    a = ctx['users'][0]
    me = call('GET', '/auth/me', a['token']).json()
    assert me['role'] == 'user' and not me['is_admin'] and set(me['admin_permissions'].values()) == {'none'}
    for method in ['GET', 'PUT']:
        r = call(method, '/admin/permissions', a['token'], **({'json': {'identifier': a['phone'], 'permissions': {}}} if method == 'PUT' else {}))
        assert r.status_code == 403 and 'Super admin' in r.json()['detail']
    r = call('PUT', '/admin/permissions', ctx['admin'], json={'identifier': PHONE, 'permissions': {}})
    assert r.status_code == 409 and 'locked' in r.json()['detail']

def test_identifier_resolution_and_unique(ctx):
    a = ctx['users'][0]
    for identifier in [a['phone'], a['email'].upper(), a['user']['user_id'].lower()]:
        assert grant(ctx, {'claims': 'view'}, identifier)['user_id'] == a['user']['user_id']
        r = call('GET', '/admin/permissions', ctx['admin'], params={'identifier': identifier})
        assert r.status_code == 200 and r.json()[0]['permissions']['claims'] == 'view'
    db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    assert db.role_permissions.count_documents({'user_id': a['user']['user_id']}) == 1
    assert any(i.get('unique') and i['key'] == [('user_id', 1)] for i in db.role_permissions.index_information().values())

READS = {'users': '/admin/users?q=TEST_', 'brands': '/admin/brands/{slug}/affiliate', 'clicks': '/admin/clicks', 'postbacks': '/admin/postback-logs', 'claims': '/admin/order-claims', 'withdrawals': '/admin/withdrawals', 'gift_cards': '/admin/gift-cards/orders', 'content': '/admin/spotlight', 'reviews': '/admin/reviews'}
WRITES = {'brands': ('PUT', '/admin/brands/TEST_nonexistent', {'active': True}), 'claims': ('POST', '/admin/order-claims/TEST_nonexistent/approve', {}), 'withdrawals': ('POST', '/admin/withdrawals/TEST_nonexistent/approve', {}), 'gift_cards': ('PATCH', '/admin/gift-cards/orders/TEST_nonexistent', {'admin_notes': 'TEST_'}), 'content': ('PUT', '/admin/banners/TEST_nonexistent', {'title': 'TEST_'}), 'reviews': ('POST', '/admin/reviews/TEST_nonexistent/approve', {})}

@pytest.mark.parametrize('section', list(READS))
def test_section_matrix(ctx, section):
    token = ctx['users'][0]['token']
    for level in ['view', 'edit']:
        grant(ctx, {section: level})
        for key, path in READS.items():
            r = call('GET', path.format(slug=ctx['slug']), token)
            assert r.status_code == (200 if key == section else 403), (section, level, path, r.status_code, r.text)
            assert '"_id"' not in r.text and 'screenshot_path' not in r.text
        assert call('GET', '/admin/permissions', token).status_code == 403
        if section in WRITES:
            method, path, body = WRITES[section]
            r = call(method, path, token, json=body)
            assert r.status_code == (403 if level == 'view' else 404), r.text
        catalog = call('GET', '/admin/catalog', token).json()
        assert bool(catalog['brands']) == (section == 'brands')
        assert bool(catalog['banners']) == (section == 'content')
    grant(ctx, {})
    assert call('GET', READS[section].format(slug=ctx['slug']), token).status_code == 403
    assert call('GET', '/auth/me', token).json()['is_admin'] is False

def test_claim_brands_and_click_window(ctx):
    a = ctx['users'][0]
    brands = call('GET', '/wallet/order-claims/brands', a['token']).json()
    db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    for b in brands:
        stored = db.brands.find_one({'slug': b['slug']})
        assert stored['active'] and stored['cashback_pct'] > 0 and not stored.get('deleted')
    r = call('GET', '/wallet/order-claims/clicks', a['token'], params={'brand_slug': ctx['slug'], 'order_date': ctx['date']})
    assert [x['click_id'] for x in r.json()['clicks']] == [ctx['clicks'][0]]
    for offset, expected in [(1, True), (2, False)]:
        day = (datetime.now(timezone.utc).date() - timedelta(days=offset)).isoformat()
        r = call('GET', '/wallet/order-claims/clicks', a['token'], params={'brand_slug': ctx['slug'], 'order_date': day})
        assert bool(r.json()['clicks']) == expected
        assert r.json()['message']

def test_claim_invalid_fields_and_files(ctx):
    for field, value, status in [('click_id', ctx['clicks'][1], 400), ('order_date', '2099-01-01', 422), ('order_date', 'garbage', 422), ('order_amount', '0', 422), ('order_id', 'a', 422), ('product_name', 'x', 422)]:
        body = payload(ctx); body[field] = value
        r = submit(ctx, body)
        assert r.status_code == status and r.json()['detail'], r.text
    body = payload(ctx); del body['click_id']
    assert submit(ctx, body).status_code == 422
    for content, mime, status in [(b'%PDF-1.4', 'application/pdf', 400), (b'plain text', 'image/png', 400), (PNG + b'x' * (5 * 1024 * 1024), 'image/png', 413)]:
        r = submit(ctx, content=content, mime=mime)
        assert r.status_code == status and r.json()['detail'], r.text

def test_claim_private_upload_review_and_persistence(ctx):
    body = payload(ctx); r = submit(ctx, body)
    assert r.status_code == 200, r.text
    claim = r.json(); cid = claim['id']
    assert all(str(claim[k]) == str(v) for k, v in body.items() if k != 'order_amount')
    assert claim['order_amount'] == 123.45 and claim['click_matched']
    assert 'screenshot_path' not in r.text and '"_id"' not in r.text
    wallet = call('GET', '/wallet', ctx['users'][0]['token']).json()
    assert any(c['id'] == cid and c['order_id'] == body['order_id'] for c in wallet['order_claims'])
    path = claim['screenshot_url'].removeprefix('/api')
    for token in [ctx['users'][0]['token'], ctx['admin']]:
        img = call('GET', path, token)
        assert img.status_code == 200 and img.content == PNG
        assert img.headers['content-type'] == 'image/png' and 'no-store' in img.headers['cache-control']
    assert call('GET', path).status_code == 401
    assert call('GET', path, ctx['users'][1]['token']).status_code == 404
    grant(ctx, {'claims': 'view'}, ctx['users'][1]['phone'])
    assert call('GET', path, ctx['users'][1]['token']).content == PNG
    assert call('POST', '/admin/order-claims/' + cid + '/approve', ctx['users'][1]['token']).status_code == 403
    grant(ctx, {'claims': 'edit'}, ctx['users'][1]['phone'])
    r = call('POST', '/admin/order-claims/' + cid + '/reject', ctx['users'][1]['token'])
    assert r.status_code == 200 and r.json()['admin_notes'] == '' and r.json()['status'] == 'Rejected'
    assert call('POST', '/admin/order-claims/' + cid + '/approve', ctx['admin']).status_code == 409
    rows = call('GET', '/admin/order-claims', ctx['admin']).json()
    assert next(c for c in rows if c['id'] == cid)['status'] == 'Rejected'

def test_truncated_image_rejected(ctx):
    r = submit(ctx, content=b'\x89PNGnot-a-real-image')
    assert r.status_code == 400, f'Truncated fake PNG accepted: {r.status_code} {r.text}'

def test_screenshot_private_cache_header(ctx):
    cid = ctx['claims'][0]
    r = call('GET', '/order-claims/' + cid + '/screenshot', ctx['users'][0]['token'])
    # The preview edge normalizes private API responses but must retain no-store.
    assert 'no-store' in r.headers['cache-control'], r.headers['cache-control']

def test_super_reads_all_sections(ctx):
    for section, path in READS.items():
        r = call('GET', path.format(slug=ctx['slug']), ctx['admin'])
        assert r.status_code == 200 and isinstance(r.json(), (dict, list)), (section, r.text)
    for path in ['/admin/permissions', '/admin/catalog', '/admin/gift-cards/settings']:
        r = call('GET', path, ctx['admin'])
        assert r.status_code == 200 and isinstance(r.json(), (dict, list)), r.text

def test_permissions_edit_cannot_grant_super(ctx):
    a = ctx['users'][0]
    grant(ctx, {'permissions': 'edit', 'claims': 'view'})
    for method in ['GET', 'PUT']:
        r = call(method, '/admin/permissions', a['token'], **({'json': {'identifier': a['phone'], 'permissions': {'claims': 'edit'}}} if method == 'PUT' else {}))
        assert r.status_code == 403 and r.json()['detail'] == 'Super admin only'
    grant(ctx, {})

if __name__ == '__main__':
    if sys.argv[1] == 'setup':
        s = setup()
        grant(s, {'claims': 'view', 'brands': 'view', 'content': 'view', 'clicks': 'view', 'postbacks': 'view', 'withdrawals': 'view'})
        r = submit(s); assert r.status_code == 200, r.text
        s['browser_claim'] = r.json()['id']
        STATE.write_text(json.dumps(s))
        print('Browser fixture created; tokens kept private in state file')
    elif sys.argv[1] == 'cleanup':
        cleanup(json.loads(STATE.read_text())); STATE.unlink(); print('Browser fixture cleaned')