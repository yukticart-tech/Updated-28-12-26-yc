import json
import os
import re
import secrets
import uuid
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError, field_validator
from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.errors import DuplicateKeyError

from ledger import money, now_iso, wallet_lock


AFFILIATE_INDEXES = {
    "clicks": [
        IndexModel([("click_id", ASCENDING)], name="click_id", unique=True),
        IndexModel([("user_id", ASCENDING), ("brand_slug", ASCENDING), ("timestamp", DESCENDING)], name="user_brand_time"),
    ],
    "postback_logs": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("transaction_id", ASCENDING), ("received_at", DESCENDING)], name="transaction_received"),
    ],
    "wallet_transactions": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("transaction_id", ASCENDING)], name="transaction_id", unique=True, sparse=True),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_created"),
    ],
}


def affiliate_settings(brand: dict) -> dict:
    data = brand.get("affiliate") or {}
    return {
        "network_name": data.get("network_name", ""),
        "tracking_url_template": data.get("tracking_url_template", ""),
        "sub_id_param": data.get("sub_id_param", "click_id"),
        "user_cashback_percent": float(data.get("user_cashback_percent", 0)),
        "max_cashback_cap": data.get("max_cashback_cap"),
        "is_active": bool(data.get("is_active", False)),
    }


def redirect_url(template: str, sub_id_param: str, click_id: str) -> str:
    parts = urlsplit(template)
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != sub_id_param]
    params.append((sub_id_param, click_id))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))


class AffiliateSettingsIn(BaseModel):
    network_name: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9_.-]+$")
    tracking_url_template: str = Field(min_length=8, max_length=2000)
    sub_id_param: str = Field(default="click_id", min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    user_cashback_percent: float = Field(ge=0, le=100)
    max_cashback_cap: Optional[float] = Field(default=None, ge=0, le=1000000)
    is_active: bool = True

    @field_validator("network_name")
    @classmethod
    def normalize_network(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("tracking_url_template")
    @classmethod
    def valid_template(cls, value: str) -> str:
        value = value.strip()
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("Tracking URL must be a valid https:// URL")
        return value


class AffiliateSettingsOut(BaseModel):
    brand_slug: str
    network_name: str
    tracking_url_template: str
    sub_id_param: str
    user_cashback_percent: float
    max_cashback_cap: Optional[float] = None
    is_active: bool


class ClickIn(BaseModel):
    slug: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9-]+$")


class ClickOut(BaseModel):
    click_id: str
    brand: str
    url: str
    timestamp: str


class ClickAdminOut(BaseModel):
    click_id: str
    user_id: str
    brand_slug: str
    network_name: str
    timestamp: str
    status: str
    transaction_id: Optional[str] = None


STATUS_MAP = {
    "pending": "pending", "tracked": "pending",
    "confirmed": "confirmed", "approved": "confirmed", "sale": "confirmed",
    "rejected": "rejected", "declined": "rejected", "cancelled": "rejected", "canceled": "rejected",
}


class PostbackIn(BaseModel):
    click_id: str = Field(min_length=1, max_length=100)
    transaction_id: str = Field(min_length=1, max_length=160)
    order_amount: float = Field(ge=0, le=100000000)
    commission_amount: float = Field(ge=0, le=100000000)
    status: str

    @field_validator("status")
    @classmethod
    def valid_status(cls, value: str) -> str:
        status = STATUS_MAP.get(value.strip().lower())
        if not status:
            raise ValueError("Status must be pending, confirmed, or rejected")
        return status


class PostbackOut(BaseModel):
    accepted: bool
    idempotent: bool
    transaction_id: str
    status: str
    cashback_amount: float


class PostbackLogOut(BaseModel):
    id: str
    network_name: str
    method: str
    raw_payload: str
    authorized: bool
    processing_status: str
    transaction_id: Optional[str] = None
    received_at: str


def safe_raw(data: dict[str, Any]) -> str:
    redacted = {k: ("[REDACTED]" if k.lower() in {"secret", "postback_secret", "token"} else v) for k, v in data.items()}
    return json.dumps(redacted, default=str, separators=(",", ":"))[:20000]


async def request_payload(request: Request) -> dict[str, Any]:
    data: dict[str, Any] = dict(request.query_params)
    if request.method == "POST":
        content_type = request.headers.get("content-type", "").lower()
        if "application/json" in content_type:
            body = await request.json()
            if not isinstance(body, dict):
                raise HTTPException(422, "Postback body must be an object")
            data.update(body)
        elif "form" in content_type:
            data.update(dict(await request.form()))
    return data


def safe_malformed_body(data: bytes) -> str:
    text = data.decode("utf-8", errors="replace")[:20000]
    return re.sub(r'(?i)("?(?:secret|postback_secret|token)"?\s*:\s*")([^"\\]*)', r'\1[REDACTED]', text)


def build_affiliate_router(db, current_user, rbac) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.post("/clicks", response_model=ClickOut)
    async def create_click(body: ClickIn, user=Depends(current_user)):
        brand = await db.brands.find_one(
            {"slug": body.slug, "active": True, "deleted": {"$ne": True}},
            {"_id": 0, "slug": 1, "name": 1, "affiliate": 1},
        )
        if not brand:
            raise HTTPException(404, "Brand not found")
        settings = affiliate_settings(brand)
        if not settings["is_active"] or not settings["tracking_url_template"]:
            raise HTTPException(409, "Cashback tracking is not available for this brand yet")
        click_id = str(uuid.uuid4())
        timestamp = now_iso()
        doc = {
            "click_id": click_id,
            "user_id": user["user_id"],
            "brand_slug": brand["slug"],
            "network_name": settings["network_name"],
            "timestamp": timestamp,
            "status": "clicked",
        }
        await db.clicks.insert_one(doc.copy())
        url = redirect_url(settings["tracking_url_template"], settings["sub_id_param"], click_id)
        return ClickOut(click_id=click_id, brand=brand["name"], url=url, timestamp=timestamp)

    @router.api_route("/postback/{network}", methods=["GET", "POST"], response_model=PostbackOut)
    async def receive_postback(network: str, request: Request, x_postback_secret: Optional[str] = Header(default=None)):
        network = network.strip().lower()
        if not re.fullmatch(r"[a-z0-9_.-]{1,60}", network):
            raise HTTPException(404, "Unknown affiliate network")
        try:
            raw = await request_payload(request)
        except (json.JSONDecodeError, UnicodeDecodeError):
            query = dict(request.query_params)
            supplied_secret = x_postback_secret or str(query.get("secret") or query.get("postback_secret") or "")
            expected_secret = os.environ.get("POSTBACK_SECRET")
            authorized = bool(expected_secret and supplied_secret and secrets.compare_digest(supplied_secret, expected_secret))
            await db.postback_logs.insert_one({
                "id": str(uuid.uuid4()), "network_name": network, "method": request.method,
                "raw_payload": safe_malformed_body(await request.body()), "authorized": authorized,
                "processing_status": "invalid_json", "transaction_id": query.get("transaction_id"),
                "received_at": now_iso(),
            })
            if not expected_secret:
                raise HTTPException(503, "Postback processing is not configured")
            if not authorized:
                raise HTTPException(401, "Invalid postback secret")
            raise HTTPException(400, "Postback body is not valid JSON")
        supplied_secret = x_postback_secret or str(raw.get("secret") or raw.get("postback_secret") or "")
        expected_secret = os.environ.get("POSTBACK_SECRET")
        authorized = bool(expected_secret and supplied_secret and secrets.compare_digest(supplied_secret, expected_secret))
        log_id = str(uuid.uuid4())
        received_at = now_iso()
        log = {
            "id": log_id, "network_name": network, "method": request.method,
            "raw_payload": safe_raw(raw), "authorized": authorized,
            "processing_status": "received" if authorized else "unauthorized",
            "transaction_id": str(raw.get("transaction_id") or "") or None,
            "received_at": received_at,
        }
        await db.postback_logs.insert_one(log.copy())
        if not expected_secret:
            raise HTTPException(503, "Postback processing is not configured")
        if not authorized:
            raise HTTPException(401, "Invalid postback secret")
        clean_payload = {k: v for k, v in raw.items() if k not in {"secret", "postback_secret"}}
        try:
            body = PostbackIn.model_validate(clean_payload)
        except ValidationError as exc:
            await db.postback_logs.update_one({"id": log_id}, {"$set": {"processing_status": "invalid"}})
            raise HTTPException(422, exc.errors(include_context=False))

        click = await db.clicks.find_one({"click_id": body.click_id, "network_name": network}, {"_id": 0})
        if not click:
            await db.postback_logs.update_one({"id": log_id}, {"$set": {"processing_status": "click_not_found"}})
            raise HTTPException(404, "Click not found for this network")
        brand = await db.brands.find_one({"slug": click["brand_slug"]}, {"_id": 0, "name": 1, "affiliate": 1})
        settings = affiliate_settings(brand or {})
        if settings["network_name"] != network:
            await db.postback_logs.update_one({"id": log_id}, {"$set": {"processing_status": "network_mismatch"}})
            raise HTTPException(409, "Affiliate network does not match brand configuration")
        amount = money(body.commission_amount * settings["user_cashback_percent"] / 100)
        if settings["max_cashback_cap"] is not None:
            amount = min(amount, money(settings["max_cashback_cap"]))

        async with wallet_lock(db, click["user_id"]):
            existing = await db.wallet_transactions.find_one({"transaction_id": body.transaction_id}, {"_id": 0})
            if existing and (existing.get("type") != "cashback" or existing.get("click_id") != body.click_id):
                await db.postback_logs.update_one({"id": log_id}, {"$set": {"processing_status": "transaction_conflict"}})
                raise HTTPException(409, "Transaction ID is already linked to another click")
            update = {
                "user_id": click["user_id"], "brand_slug": click["brand_slug"], "brand_name": (brand or {}).get("name", click["brand_slug"]),
                "network_name": network,
                "click_id": body.click_id, "transaction_id": body.transaction_id,
                "order_amount": money(body.order_amount), "commission_amount": money(body.commission_amount),
                "cashback_rate": settings["user_cashback_percent"], "amount": amount,
                "type": "cashback", "status": body.status, "updated_at": now_iso(),
            }
            if existing:
                await db.wallet_transactions.update_one({"transaction_id": body.transaction_id}, {"$set": update})
                idempotent = True
            else:
                doc = {**update, "id": str(uuid.uuid4()), "created_at": now_iso()}
                try:
                    await db.wallet_transactions.insert_one(doc.copy())
                    idempotent = False
                except DuplicateKeyError:
                    raced = await db.wallet_transactions.find_one({"transaction_id": body.transaction_id}, {"_id": 0})
                    if not raced or raced.get("type") != "cashback" or raced.get("click_id") != body.click_id:
                        raise HTTPException(409, "Transaction ID is already linked to another click")
                    await db.wallet_transactions.update_one({"transaction_id": body.transaction_id}, {"$set": update})
                    idempotent = True
        await db.clicks.update_one({"click_id": body.click_id}, {"$set": {
            "status": body.status, "transaction_id": body.transaction_id, "updated_at": now_iso(),
        }})
        await db.postback_logs.update_one({"id": log_id}, {"$set": {
            "processing_status": "processed", "transaction_id": body.transaction_id,
            "wallet_status": body.status, "cashback_amount": amount,
        }})
        return PostbackOut(accepted=True, idempotent=idempotent, transaction_id=body.transaction_id,
                           status=body.status, cashback_amount=amount)

    @router.get("/admin/brands/{slug}/affiliate", response_model=AffiliateSettingsOut)
    async def get_affiliate(slug: str, user=Depends(rbac.require("brands", "view"))):
        brand = await db.brands.find_one({"slug": slug, "deleted": {"$ne": True}}, {"_id": 0, "slug": 1, "affiliate": 1})
        if not brand:
            raise HTTPException(404, "Brand not found")
        return AffiliateSettingsOut(brand_slug=slug, **affiliate_settings(brand))

    @router.put("/admin/brands/{slug}/affiliate", response_model=AffiliateSettingsOut)
    async def update_affiliate(slug: str, body: AffiliateSettingsIn, user=Depends(rbac.require("brands", "edit"))):
        settings = body.model_dump()
        result = await db.brands.update_one({"slug": slug, "deleted": {"$ne": True}}, {"$set": {
            "affiliate": settings, "affiliate_updated_at": now_iso(), "affiliate_updated_by": user["phone"],
        }})
        if not result.matched_count:
            raise HTTPException(404, "Brand not found")
        return AffiliateSettingsOut(brand_slug=slug, **settings)

    @router.get("/admin/clicks", response_model=list[ClickAdminOut])
    async def admin_clicks(limit: int = Query(default=100, ge=1, le=500), user=Depends(rbac.require("clicks", "view"))):
        docs = await db.clicks.find({}, {"_id": 0}).sort("timestamp", DESCENDING).to_list(limit)
        return [{
            "click_id": d["click_id"], "user_id": d.get("user_id", d.get("user_phone", "")),
            "brand_slug": d["brand_slug"], "network_name": d.get("network_name", "legacy"),
            "timestamp": d.get("timestamp", d.get("clicked_at", "")), "status": d.get("status", "clicked"),
            "transaction_id": d.get("transaction_id"),
        } for d in docs]

    @router.get("/admin/postback-logs", response_model=list[PostbackLogOut])
    async def admin_postback_logs(limit: int = Query(default=100, ge=1, le=500), user=Depends(rbac.require("postbacks", "view"))):
        return await db.postback_logs.find({}, {"_id": 0}).sort("received_at", DESCENDING).to_list(limit)

    return router