import os
import re
import secrets
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
from pymongo.errors import DuplicateKeyError

from ledger import money, now_iso


ORDER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAYMENT_STATUSES = {"awaiting_payment", "pending_verification", "verified", "rejected"}
FULFILLMENT_STATUSES = {"pending", "delivered", "failed"}

GIFT_CARD_INDEXES = {
    "gift_card_orders": [
        IndexModel([("order_id", ASCENDING)], name="order_id", unique=True,
                   partialFilterExpression={"order_id": {"$type": "string"}}),
        IndexModel([("payment_utr", ASCENDING)], name="payment_utr", unique=True,
                   partialFilterExpression={"payment_utr": {"$type": "string"}}),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_id_created"),
        IndexModel([("payment_status", ASCENDING), ("created_at", DESCENDING)], name="payment_created"),
    ],
    "app_settings": [IndexModel([("key", ASCENDING)], name="key", unique=True)],
}


class GiftCardOrderCreate(BaseModel):
    brand_slug: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")
    denomination: int = Field(ge=100, le=100000)
    quantity: int = Field(default=1, ge=1, le=1)


class PaymentSubmission(BaseModel):
    delivery_email: str = Field(min_length=5, max_length=120)
    payment_utr: str = Field(pattern=r"^\d{12}$")

    @field_validator("delivery_email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Enter a valid delivery email")
        return value


class GiftCardOrderOut(BaseModel):
    order_id: str
    user_id: str
    brand_slug: str
    brand_name: str
    denomination: int
    quantity: int
    discount_percent: float
    payable_amount: float
    delivery_email: str = ""
    payment_utr: Optional[str] = None
    payment_status: str
    fulfillment_mode: str
    fulfillment_status: str
    admin_notes: str = ""
    delivered_at: Optional[str] = None
    created_at: str
    provider_ref_id: Optional[str] = None


class GiftCardConfigOut(BaseModel):
    enabled: bool
    manual_upi_id: str
    manual_upi_name: str


class GiftCardSettingsIn(BaseModel):
    manual_enabled: bool


class GiftCardSettingsOut(BaseModel):
    manual_enabled: bool
    manual_upi_id: str
    manual_upi_name: str


class AdminGiftCardUpdate(BaseModel):
    payment_status: Optional[Literal["verified", "rejected"]] = None
    fulfillment_status: Optional[Literal["pending", "delivered", "failed"]] = None
    admin_notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("payment_status", "fulfillment_status", "admin_notes")
    @classmethod
    def reject_explicit_null(cls, value):
        if value is None:
            raise ValueError("Field cannot be null")
        return value


async def manual_enabled(db) -> bool:
    settings = await db.app_settings.find_one({"key": "gift_card_orders"}, {"_id": 0, "manual_enabled": 1})
    return bool((settings or {}).get("manual_enabled", False))


def manual_payment_config() -> tuple[str, str]:
    return os.environ["MANUAL_UPI_ID"].strip(), os.environ["MANUAL_UPI_NAME"].strip()


def new_order_id() -> str:
    return "YCGC-" + "".join(secrets.choice(ORDER_ALPHABET) for _ in range(6))


async def fulfill_via_pinelabs(order: dict) -> dict:
    if order.get("fulfillment_mode") != "pinelabs_api":
        raise ValueError("Pine Labs fulfillment is only valid in pinelabs_api mode")
    raise NotImplementedError("Pine Labs fulfillment is not active yet")


def build_giftcard_router(db, current_user, rbac) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/gift-cards/config", response_model=GiftCardConfigOut)
    async def gift_card_config():
        enabled = await manual_enabled(db)
        upi_id, upi_name = manual_payment_config()
        return GiftCardConfigOut(enabled=enabled, manual_upi_id=upi_id if enabled else "",
                                 manual_upi_name=upi_name if enabled else "")

    @router.post("/gift-cards/orders", response_model=GiftCardOrderOut)
    async def create_order(body: GiftCardOrderCreate, user=Depends(current_user)):
        if not await manual_enabled(db):
            raise HTTPException(409, "Gift card payments are coming soon")
        upi_id, upi_name = manual_payment_config()
        if not upi_id or not upi_name:
            raise HTTPException(503, "Manual gift card payments are not configured")
        brand = await db.brands.find_one(
            {"slug": body.brand_slug, "active": True, "deleted": {"$ne": True}},
            {"_id": 0, "slug": 1, "name": 1, "denoms": 1, "gift_card_discount_pct": 1},
        )
        if not brand:
            raise HTTPException(404, "Brand not found")
        if body.denomination not in (brand.get("denoms") or []):
            raise HTTPException(400, "Choose an available gift card denomination")
        discount = float(brand.get("gift_card_discount_pct", 0))
        payable = money(body.denomination * body.quantity * (1 - discount / 100))
        base = {
            "user_id": user["user_id"], "brand_slug": brand["slug"], "brand_name": brand["name"],
            "denomination": body.denomination, "quantity": 1, "discount_percent": discount,
            "payable_amount": payable, "delivery_email": "", "payment_utr": None,
            "payment_status": "awaiting_payment", "fulfillment_mode": "manual", "fulfillment_status": "pending",
            "admin_notes": "", "delivered_at": None, "provider_ref_id": None, "created_at": now_iso(),
        }
        for _ in range(30):
            doc = {**base, "order_id": new_order_id()}
            try:
                await db.gift_card_orders.insert_one(doc.copy())
                return GiftCardOrderOut(**doc)
            except DuplicateKeyError:
                continue
        raise HTTPException(503, "Could not create a gift card order, please try again")

    @router.post("/gift-cards/orders/{order_id}/submit-payment", response_model=GiftCardOrderOut)
    async def submit_payment(order_id: str, body: PaymentSubmission, user=Depends(current_user)):
        update = {"delivery_email": body.delivery_email, "payment_utr": body.payment_utr,
                  "payment_status": "pending_verification"}
        try:
            order = await db.gift_card_orders.find_one_and_update(
                {"order_id": order_id.upper(), "user_id": user["user_id"], "payment_status": {"$in": ["awaiting_payment", "rejected"]}},
                {"$set": update}, projection={"_id": 0}, return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            raise HTTPException(409, "This UPI reference number was already submitted")
        if order:
            return order
        existing = await db.gift_card_orders.find_one({"order_id": order_id.upper(), "user_id": user["user_id"]}, {"_id": 0, "payment_status": 1})
        if not existing:
            raise HTTPException(404, "Gift card order not found")
        raise HTTPException(409, f"Payment is already {existing['payment_status'].replace('_', ' ')}")

    @router.get("/gift-cards/orders/me", response_model=list[GiftCardOrderOut])
    async def my_orders(user=Depends(current_user)):
        return await db.gift_card_orders.find(
            {"user_id": user["user_id"], "order_id": {"$exists": True}}, {"_id": 0},
        ).sort("created_at", DESCENDING).to_list(None)

    @router.get("/admin/gift-cards/settings", response_model=GiftCardSettingsOut)
    async def admin_settings(user=Depends(rbac.require("gift_cards", "view"))):
        upi_id, upi_name = manual_payment_config()
        return GiftCardSettingsOut(manual_enabled=await manual_enabled(db), manual_upi_id=upi_id, manual_upi_name=upi_name)

    @router.patch("/admin/gift-cards/settings", response_model=GiftCardSettingsOut)
    async def update_settings(body: GiftCardSettingsIn, user=Depends(rbac.require("gift_cards", "edit"))):
        upi_id, upi_name = manual_payment_config()
        if body.manual_enabled and (not upi_id or not upi_name):
            raise HTTPException(503, "Add the manual UPI ID and payee name before enabling orders")
        await db.app_settings.update_one({"key": "gift_card_orders"}, {"$set": {
            "key": "gift_card_orders", "manual_enabled": body.manual_enabled,
        }}, upsert=True)
        return GiftCardSettingsOut(manual_enabled=body.manual_enabled, manual_upi_id=upi_id, manual_upi_name=upi_name)

    @router.get("/admin/gift-cards/orders", response_model=list[GiftCardOrderOut])
    async def admin_orders(
        payment_status: Optional[str] = Query(default=None), fulfillment_status: Optional[str] = Query(default=None),
        user_id: Optional[str] = Query(default=None), limit: int = Query(default=200, ge=1, le=1000),
        user=Depends(rbac.require("gift_cards", "view")),
    ):
        query = {"order_id": {"$exists": True}}
        if payment_status:
            if payment_status not in PAYMENT_STATUSES:
                raise HTTPException(422, "Unknown payment status")
            query["payment_status"] = payment_status
        if fulfillment_status:
            if fulfillment_status not in FULFILLMENT_STATUSES:
                raise HTTPException(422, "Unknown fulfillment status")
            query["fulfillment_status"] = fulfillment_status
        if user_id:
            query["user_id"] = user_id.strip().upper()
        return await db.gift_card_orders.find(query, {"_id": 0}).sort("created_at", DESCENDING).to_list(limit)

    @router.patch("/admin/gift-cards/orders/{order_id}", response_model=GiftCardOrderOut)
    async def update_order(order_id: str, body: AdminGiftCardUpdate,
                           user=Depends(rbac.require("gift_cards", "edit"))):
        data = body.model_dump(exclude_unset=True)
        if not data:
            raise HTTPException(400, "Nothing to update")
        current = await db.gift_card_orders.find_one({"order_id": order_id.upper()}, {"_id": 0})
        if not current:
            raise HTTPException(404, "Gift card order not found")
        target_payment = data.get("payment_status", current["payment_status"])
        target_fulfillment = data.get("fulfillment_status", current["fulfillment_status"])
        changing_payment = "payment_status" in data
        changing_fulfillment = "fulfillment_status" in data
        if changing_payment and current["payment_status"] != "pending_verification":
            raise HTTPException(409, "Only payments pending verification can be verified or rejected")
        if changing_fulfillment and current["fulfillment_status"] == "delivered":
            raise HTTPException(409, "Delivered orders cannot be changed")
        if changing_fulfillment and target_fulfillment == current["fulfillment_status"]:
            raise HTTPException(409, f"Fulfillment is already {target_fulfillment}")
        if target_fulfillment in {"delivered", "failed"} and target_payment != "verified":
            raise HTTPException(409, "Verify payment before updating fulfillment")
        if target_payment == "rejected":
            data["fulfillment_status"] = "pending"
            data["delivered_at"] = None
        elif target_fulfillment == "delivered":
            data["delivered_at"] = now_iso()
        elif "fulfillment_status" in data:
            data["delivered_at"] = None
        order = await db.gift_card_orders.find_one_and_update(
            {"order_id": order_id.upper(), "payment_status": current["payment_status"],
             "fulfillment_status": current["fulfillment_status"]},
            {"$set": data}, projection={"_id": 0}, return_document=ReturnDocument.AFTER,
        )
        if not order:
            raise HTTPException(409, "Order changed, refresh and try again")
        return order

    return router