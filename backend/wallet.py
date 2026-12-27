import re
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from pymongo import DESCENDING, ReturnDocument

from ledger import balances, money, now_iso, wallet_lock


class WalletOut(BaseModel):
    pending_total: float
    confirmed_total: float
    withdrawn_total: float
    cashback: list[dict]
    withdrawals: list[dict]
    selections: list[dict]
    order_claims: list[dict]
    giftcard_orders: list[dict]


class WithdrawIn(BaseModel):
    amount: float = Field(ge=10, le=1000000)
    upi_id: str = Field(min_length=5, max_length=60)

    @field_validator("upi_id")
    @classmethod
    def valid_upi(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[a-zA-Z0-9._-]{2,}@[a-zA-Z]{2,}", value):
            raise ValueError("Enter a valid UPI ID, e.g. name@okaxis")
        return value


class WithdrawalOut(BaseModel):
    id: str
    user_id: str
    amount: float
    upi_id: str
    type: str
    status: str
    created_at: str
    updated_at: Optional[str] = None
    reviewed_at: Optional[str] = None
    reviewed_by: Optional[str] = None
    paid_at: Optional[str] = None
    utr: Optional[str] = None


class WithdrawalAction(BaseModel):
    utr: Optional[str] = Field(default=None, max_length=60)


def build_wallet_router(db, current_user, rbac) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/wallet", response_model=WalletOut)
    async def wallet(user=Depends(current_user)):
        user_id = user["user_id"]
        phone = user["phone"]
        own = {"user_phone": phone}
        public = {"_id": 0, "user_phone": 0}
        txs = await db.wallet_transactions.find({"user_id": user_id, "type": "cashback"}, {"_id": 0}).sort("created_at", DESCENDING).to_list(500)
        cashback = [{
            "id": tx["id"], "store": tx.get("brand_name") or tx.get("brand_slug", "").replace("-", " ").title(),
            "amount": tx.get("amount", 0), "status": tx.get("status", "pending").title(),
            "note": f"Affiliate transaction {tx.get('transaction_id', '')}", "created_at": tx.get("created_at", tx.get("updated_at")),
        } for tx in txs]
        withdrawals = await db.wallet_transactions.find({"user_id": user_id, "type": "withdrawal"}, {"_id": 0}).sort("created_at", DESCENDING).to_list(200)
        selections = await db.wallet_selections.find(own, public).sort("created_at", DESCENDING).to_list(200)
        claims = await db.order_claims.find(own, {**public, "order_id_normalized": 0, "duplicate_claim_id": 0,
                                                  "screenshot_path": 0, "screenshot_content_type": 0}).sort("created_at", DESCENDING).to_list(200)
        orders = await db.gift_card_orders.find(
            {"user_id": user_id, "order_id": {"$exists": True}}, {"_id": 0},
        ).sort("created_at", DESCENDING).to_list(200)
        totals = await balances(db, user_id)
        return WalletOut(pending_total=totals["pending"], confirmed_total=totals["confirmed"],
                         withdrawn_total=totals["withdrawn"], cashback=cashback, withdrawals=withdrawals,
                         selections=selections, order_claims=claims, giftcard_orders=orders)

    @router.post("/wallet/withdraw", response_model=WithdrawalOut)
    async def request_withdrawal(body: WithdrawIn, user=Depends(current_user)):
        user_id = user["user_id"]
        amount = money(body.amount)
        async with wallet_lock(db, user_id):
            totals = await balances(db, user_id)
            if amount > totals["confirmed"]:
                raise HTTPException(400, "Withdrawal amount exceeds confirmed balance")
            doc = {
                "id": str(uuid.uuid4()), "user_id": user_id, "amount": amount, "upi_id": body.upi_id,
                "type": "withdrawal", "status": "requested", "created_at": now_iso(),
            }
            await db.wallet_transactions.insert_one(doc.copy())
            await db.users.update_one({"phone": user["phone"]}, {"$set": {"upi_id": body.upi_id}})
        return WithdrawalOut(**doc)

    @router.get("/admin/withdrawals", response_model=list[WithdrawalOut])
    async def admin_withdrawals(status: Optional[str] = Query(default=None), limit: int = Query(default=200, ge=1, le=500),
                                user=Depends(rbac.require("withdrawals", "view"))):
        query = {"type": "withdrawal"}
        if status:
            query["status"] = status.lower()
        return await db.wallet_transactions.find(query, {"_id": 0}).sort("created_at", DESCENDING).to_list(limit)

    @router.post("/admin/withdrawals/{withdrawal_id}/{action}", response_model=WithdrawalOut)
    async def act_withdrawal(withdrawal_id: str, action: str, body: Optional[WithdrawalAction] = None,
                             user=Depends(rbac.require("withdrawals", "edit"))):
        action = action.lower()
        if action == "approve":
            current, target, fields = "requested", "approved", {}
        elif action == "reject":
            current, target, fields = {"$in": ["requested", "approved"]}, "rejected", {}
        elif action == "mark-paid":
            utr = (body.utr if body else "") or ""
            utr = utr.strip().upper()
            if not re.fullmatch(r"[A-Z0-9-]{6,60}", utr):
                raise HTTPException(422, "A valid UTR is required to mark a withdrawal paid")
            current, target, fields = "approved", "paid", {"utr": utr, "paid_at": now_iso()}
        else:
            raise HTTPException(400, "Unknown withdrawal action")
        doc = await db.wallet_transactions.find_one_and_update(
            {"id": withdrawal_id, "type": "withdrawal", "status": current},
            {"$set": {"status": target, "reviewed_at": now_iso(), "reviewed_by": user["phone"], **fields}},
            projection={"_id": 0}, return_document=ReturnDocument.AFTER,
        )
        if doc:
            return doc
        exists = await db.wallet_transactions.find_one({"id": withdrawal_id, "type": "withdrawal"}, {"_id": 0, "status": 1})
        if not exists:
            raise HTTPException(404, "Withdrawal not found")
        raise HTTPException(409, f"Withdrawal is already {exists['status']}")

    return router