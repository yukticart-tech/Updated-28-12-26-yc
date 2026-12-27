import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


async def balances(db, user_id: str) -> dict[str, float]:
    pipeline = [
        {"$match": {"user_id": user_id}},
        {"$group": {
            "_id": None,
            "pending": {"$sum": {"$cond": [{"$and": [{"$eq": ["$type", "cashback"]}, {"$eq": ["$status", "pending"]}]}, "$amount", 0]}},
            "earned": {"$sum": {"$cond": [{"$and": [{"$eq": ["$type", "cashback"]}, {"$eq": ["$status", "confirmed"]}]}, "$amount", 0]}},
            "reserved": {"$sum": {"$cond": [{"$and": [{"$eq": ["$type", "withdrawal"]}, {"$in": ["$status", ["requested", "approved", "paid"]]}]}, "$amount", 0]}},
            "withdrawn": {"$sum": {"$cond": [{"$and": [{"$eq": ["$type", "withdrawal"]}, {"$eq": ["$status", "paid"]}]}, "$amount", 0]}},
        }},
    ]
    rows = await db.wallet_transactions.aggregate(pipeline).to_list(1)
    row = rows[0] if rows else {}
    return {
        "pending": money(row.get("pending", 0)),
        "confirmed": money(max(0, row.get("earned", 0) - row.get("reserved", 0))),
        "withdrawn": money(row.get("withdrawn", 0)),
    }


@asynccontextmanager
async def wallet_lock(db, user_id: str):
    owner = str(uuid.uuid4())
    now = now_iso()
    locked_until = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
    try:
        lock = await db.wallet_locks.find_one_and_update(
            {"_id": user_id, "$or": [{"locked_until": {"$lt": now}}, {"locked_until": {"$exists": False}}]},
            {"$set": {"owner": owner, "locked_until": locked_until}},
            upsert=True, return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError:
        raise HTTPException(409, "Wallet is being updated, please try again")
    if not lock or lock.get("owner") != owner:
        raise HTTPException(409, "Wallet is being updated, please try again")
    try:
        yield
    finally:
        await db.wallet_locks.delete_one({"_id": user_id, "owner": owner})