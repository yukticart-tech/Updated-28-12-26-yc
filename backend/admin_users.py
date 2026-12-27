import re
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

from ledger import balances
from rbac import access_for_user


USER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ADMIN_USER_INDEXES = {
    "users": [
        IndexModel([("phone", ASCENDING)], name="phone", unique=True),
        IndexModel([("user_id", ASCENDING)], name="user_id", unique=True),
        IndexModel([("email", ASCENDING)], name="email"),
    ],
}


def candidate_user_id() -> str:
    return "YC-" + "".join(secrets.choice(USER_ALPHABET) for _ in range(6))


async def assign_user_id(db, phone: str) -> str:
    existing = await db.users.find_one({"phone": phone}, {"_id": 0, "user_id": 1})
    if existing and existing.get("user_id"):
        return existing["user_id"]
    for _ in range(30):
        user_id = candidate_user_id()
        if await db.users.find_one({"user_id": user_id}, {"_id": 1}):
            continue
        try:
            result = await db.users.update_one(
                {"phone": phone, "$or": [{"user_id": {"$exists": False}}, {"user_id": ""}]},
                {"$set": {"user_id": user_id}},
            )
        except DuplicateKeyError:
            continue
        if result.modified_count:
            return user_id
        current = await db.users.find_one({"phone": phone}, {"_id": 0, "user_id": 1})
        if current and current.get("user_id"):
            return current["user_id"]
    raise RuntimeError("Could not allocate a unique user ID")


async def create_user(db, phone: str, created_at: str) -> dict:
    for _ in range(30):
        doc = {"phone": phone, "user_id": candidate_user_id(), "created_at": created_at}
        if await db.users.find_one({"user_id": doc["user_id"]}, {"_id": 1}):
            continue
        try:
            await db.users.insert_one(doc.copy())
            return doc
        except DuplicateKeyError:
            existing = await db.users.find_one({"phone": phone}, {"_id": 0})
            if existing:
                return existing
    raise RuntimeError("Could not create user with a unique ID")


async def migrate_user_links(db, phone: str, user_id: str) -> None:
    await db.clicks.update_many({"user_id": phone}, {"$set": {"user_id": user_id}})
    await db.wallet_transactions.update_many({"user_id": phone}, {"$set": {"user_id": user_id}})
    await db.order_claims.update_many({"user_phone": phone, "user_id": {"$exists": False}}, {"$set": {"user_id": user_id}})
    await db.reviews.update_many({"user_phone": phone, "user_id": {"$exists": False}}, {"$set": {"user_id": user_id}})


async def backfill_user_ids(db) -> int:
    changed = 0
    users = await db.users.find({}, {"_id": 0, "phone": 1, "user_id": 1}).to_list(None)
    for user in users:
        user_id = user.get("user_id")
        if not user_id:
            user_id = await assign_user_id(db, user["phone"])
            changed += 1
        await migrate_user_links(db, user["phone"], user_id)
    return changed


class UserSummary(BaseModel):
    user_id: str
    phone: str
    name: str = ""
    email: str = ""
    profile_complete: bool
    created_at: Optional[str] = None


class BalanceSummary(BaseModel):
    pending: float
    confirmed: float
    withdrawn: float


class User360Out(BaseModel):
    profile: dict
    balances: BalanceSummary
    wallet_transactions: list[dict]
    clicks: list[dict]
    order_claims: list[dict]
    withdrawal_requests: list[dict]
    reviews: list[dict]
    gift_card_orders: list[dict]


PROFILE_FIELDS = (
    "user_id", "phone", "name", "email", "city", "upi_id", "age", "gender", "referral_code",
    "created_at", "signup_completed_at", "updated_at",
)


def build_admin_users_router(db, rbac, super_admin_phone: str) -> APIRouter:
    router = APIRouter(prefix="/api/admin")

    @router.get("/users", response_model=list[UserSummary])
    async def search_users(
        q: Optional[str] = Query(default=None, max_length=120),
        user_id: Optional[str] = Query(default=None, max_length=20),
        phone: Optional[str] = Query(default=None, max_length=20),
        email: Optional[str] = Query(default=None, max_length=120),
        limit: int = Query(default=30, ge=1, le=100),
        admin=Depends(rbac.require("users", "view")),
    ):
        clauses = []
        if q and q.strip():
            value = re.escape(q.strip())
            clauses.append({"$or": [
                {"user_id": {"$regex": f"^{value}", "$options": "i"}},
                {"phone": {"$regex": f"^{value}"}},
                {"email": {"$regex": value, "$options": "i"}},
            ]})
        if user_id and user_id.strip():
            clauses.append({"user_id": user_id.strip().upper()})
        if phone and phone.strip():
            clauses.append({"phone": re.sub(r"\D", "", phone)})
        if email and email.strip():
            clauses.append({"email": {"$regex": f"^{re.escape(email.strip())}$", "$options": "i"}})
        if not clauses:
            raise HTTPException(400, "Enter a User ID, phone number, or email to search")
        query = clauses[0] if len(clauses) == 1 else {"$and": clauses}
        users = await db.users.find(query, {"_id": 0}).sort("created_at", DESCENDING).to_list(limit)
        return [UserSummary(
            user_id=u["user_id"], phone=u["phone"], name=u.get("name", ""), email=u.get("email", ""),
            profile_complete=bool(u.get("signup_completed_at")), created_at=u.get("created_at"),
        ) for u in users]

    @router.get("/users/{user_id}", response_model=User360Out)
    async def user_360(user_id: str, admin=Depends(rbac.require("users", "view"))):
        user_id = user_id.strip().upper()
        user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
        if not user:
            raise HTTPException(404, "User not found")
        phone = user["phone"]
        wallet_transactions = await db.wallet_transactions.find({"user_id": user_id}, {"_id": 0}).sort("created_at", DESCENDING).to_list(None)
        clicks = await db.clicks.find({"user_id": user_id}, {"_id": 0}).sort("timestamp", DESCENDING).to_list(None)
        order_claims = await db.order_claims.find(
            {"$or": [{"user_id": user_id}, {"user_phone": phone}]},
            {"_id": 0, "order_id_normalized": 0, "screenshot_path": 0, "screenshot_content_type": 0},
        ).sort("created_at", DESCENDING).to_list(None)
        reviews = await db.reviews.find(
            {"$or": [{"user_id": user_id}, {"user_phone": phone}]}, {"_id": 0},
        ).sort("created_at", DESCENDING).to_list(None)
        gift_card_orders = await db.gift_card_orders.find(
            {"user_id": user_id, "order_id": {"$exists": True}}, {"_id": 0},
        ).sort("created_at", DESCENDING).to_list(None)
        totals = await balances(db, user_id)
        profile = {field: user.get(field) for field in PROFILE_FIELDS}
        target_access = await access_for_user(db, user, super_admin_phone)
        profile.update({"profile_complete": bool(user.get("signup_completed_at")), "is_admin": target_access["is_admin"],
                        "is_super_admin": target_access["is_super_admin"], "role": target_access["role"],
                        "admin_permissions": target_access["admin_permissions"]})
        withdrawals = [tx for tx in wallet_transactions if tx.get("type") == "withdrawal"]
        return User360Out(profile=profile, balances=BalanceSummary(**totals), wallet_transactions=wallet_transactions,
                          clicks=clicks, order_claims=order_claims, withdrawal_requests=withdrawals, reviews=reviews,
                          gift_card_orders=gift_card_orders)

    return router