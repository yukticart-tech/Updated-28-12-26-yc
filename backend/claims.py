import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument

from ledger import now_iso


CLAIM_INDEXES = {
    "order_claims": [
        IndexModel([("user_phone", ASCENDING), ("created_at", DESCENDING)], name="user_created"),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_id_created"),
        IndexModel([("order_id_normalized", ASCENDING), ("created_at", DESCENDING)], name="order_created"),
    ],
}


class OrderClaimIn(BaseModel):
    store: str = Field(min_length=1, max_length=60)
    order_id: str = Field(min_length=4, max_length=60)
    amount: float = Field(gt=0, le=1000000)

    @field_validator("order_id")
    @classmethod
    def clean_order_id(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9_./-]{4,60}", value):
            raise ValueError("Order ID contains unsupported characters")
        return value


class ClaimOut(BaseModel):
    id: str
    store: str
    brand_slug: str = ""
    order_id: str
    amount: float
    status: str
    is_duplicate: bool = False
    click_matched: bool = False
    matched_click_id: Optional[str] = None
    duplicate_claim_id: Optional[str] = None
    created_at: str
    user_phone: Optional[str] = None
    reviewed_at: Optional[str] = None
    reviewed_by: Optional[str] = None


class ClaimUserOut(BaseModel):
    id: str
    store: str
    brand_slug: str
    order_id: str
    amount: float
    status: str
    is_duplicate: bool
    click_matched: bool
    matched_click_id: Optional[str] = None
    created_at: str


def build_claims_router(db, current_user, admin_user) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.post("/wallet/order-claims", response_model=ClaimUserOut)
    async def add_claim(body: OrderClaimIn, user=Depends(current_user)):
        brand = await db.brands.find_one({"name": body.store, "deleted": {"$ne": True}}, {"_id": 0, "slug": 1, "name": 1})
        if not brand:
            slug = re.sub(r"[^a-z0-9]+", "-", body.store.lower()).strip("-")
            brand = await db.brands.find_one({"slug": slug, "deleted": {"$ne": True}}, {"_id": 0, "slug": 1, "name": 1})
        if not brand:
            raise HTTPException(404, "Brand not found")
        normalized = body.order_id.upper()
        duplicate = await db.order_claims.find_one(
            {"$or": [{"order_id_normalized": normalized}, {"order_id": body.order_id}]}, {"_id": 0, "id": 1})
        cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        click = await db.clicks.find_one(
            {"user_id": user["user_id"], "brand_slug": brand["slug"], "timestamp": {"$gte": cutoff}},
            {"_id": 0, "click_id": 1}, sort=[("timestamp", DESCENDING)],
        )
        doc = {
            "id": str(uuid.uuid4()), "store": brand["name"], "brand_slug": brand["slug"],
            "order_id": body.order_id, "order_id_normalized": normalized, "amount": body.amount,
            "user_id": user["user_id"], "user_phone": user["phone"], "status": "Under review",
            "is_duplicate": bool(duplicate), "duplicate_claim_id": duplicate.get("id") if duplicate else None,
            "click_matched": bool(click), "matched_click_id": click.get("click_id") if click else None,
            "created_at": now_iso(),
        }
        await db.order_claims.insert_one(doc.copy())
        return ClaimUserOut(**doc)

    @router.get("/admin/order-claims", response_model=list[ClaimOut])
    async def admin_claims(status: Optional[str] = None, user=Depends(admin_user)):
        query = {"status": status} if status else {}
        return await db.order_claims.find(query, {"_id": 0, "order_id_normalized": 0}).sort("created_at", DESCENDING).to_list(300)

    @router.post("/admin/order-claims/{claim_id}/{action}", response_model=ClaimOut)
    async def act_claim(claim_id: str, action: str, user=Depends(admin_user)):
        status = {"approve": "Approved", "reject": "Rejected"}.get(action)
        if not status:
            raise HTTPException(400, "Unknown action")
        doc = await db.order_claims.find_one_and_update(
            {"id": claim_id, "status": "Under review"},
            {"$set": {"status": status, "reviewed_at": now_iso(), "reviewed_by": user["phone"]}},
            projection={"_id": 0, "order_id_normalized": 0}, return_document=ReturnDocument.AFTER,
        )
        if doc:
            return doc
        if not await db.order_claims.find_one({"id": claim_id}, {"_id": 1}):
            raise HTTPException(404, "Claim not found")
        raise HTTPException(409, "This claim was already reviewed")

    return router