# Wallet compatibility after legacy preview gift-card seeding was retired.
import os
import secrets

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient


load_dotenv('/app/frontend/.env')
load_dotenv('/app/backend/.env')
BASE_URL = os.environ['REACT_APP_BACKEND_URL'].rstrip('/')


@pytest.fixture
def shopper():
    phone = '8' + ''.join(str(secrets.randbelow(10)) for _ in range(9))
    otp = requests.post(f"{BASE_URL}/api/auth/otp/request", json={"phone": phone}).json()["demo_otp"]
    auth = requests.post(f"{BASE_URL}/api/auth/otp/verify", json={"phone": phone, "otp": otp}).json()
    token, user_id = auth['token'], auth['user']['user_id']
    headers = {"Authorization": f"Bearer {token}"}
    requests.post(f"{BASE_URL}/api/auth/signup", json={"name": "TEST Wallet User", "email": f"{phone}@example.com", "age": 25, "gender": "Other"}, headers=headers)
    try:
        yield headers
    finally:
        client = MongoClient(os.environ['MONGO_URL']); db = client[os.environ['DB_NAME']]
        for collection, query in (
            ('gift_card_orders', {'user_id': user_id}), ('giftcard_orders', {'user_phone': phone}),
            ('wallet_cashback', {'user_phone': phone}),
            ('wallet_selections', {'user_phone': phone}), ('sessions', {'phone': phone}),
            ('otps', {'phone': phone}), ('users', {'phone': phone}),
        ):
            db[collection].delete_many(query)
        client.close()


def test_wallet_requires_auth():
    assert requests.get(f"{BASE_URL}/api/wallet").status_code == 401


def test_wallet_does_not_seed_legacy_preview_orders(shopper):
    first = requests.get(f"{BASE_URL}/api/wallet", headers=shopper)
    second = requests.get(f"{BASE_URL}/api/wallet", headers=shopper)
    assert first.status_code == second.status_code == 200
    assert first.json()['giftcard_orders'] == second.json()['giftcard_orders'] == []