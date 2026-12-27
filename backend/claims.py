import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

import requests
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument
from starlette.concurrency import run_in_threadpool

from ledger import now_iso
from storage import APP_NAME, get_object, put_object


CLAIM_IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
CLAIM_IMAGE_MAX_BYTES = 5 * 1024 * 1024
CLAIM_INDEXES = {
    "order_claims": [
        IndexModel([("user_phone", ASCENDING), ("created_at", DESCENDING)], name="user_created"),
        IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_id_created"),
        IndexModel([("order_id_normalized", ASCENDING), ("created_at", DESCENDING)], name="order_created"),
        IndexModel([("click_id", ASCENDING)], name="click_id"),
    ],
}


class ClaimBrandOut(BaseModel):
    slug: str
    name: str


class ClaimClickOut(BaseModel):
    click_id: str
    timestamp: str
    status: str


class ClickOptionsOut(BaseModel):
    clicks: list[ClaimClickOut]
    message: str


class ClaimOut(BaseModel):
    id: str
    store: str
    brand_slug: str = ""
    order_date: Optional[str] = None
    click_id: Optional[str] = None
    order_id: str
    order_amount: Optional[float] = None
    amount: Optional[float] = None
    product_name: str = ""
    screenshot_url: Optional[str] = None
    status: str
    is_duplicate: bool = False
    click_matched: bool = False
    created_at: str
    user_phone: Optional[str] = None
    admin_notes: str = ""
    reviewed_at: Optional[str] = None
    reviewed_by: Optional[str] = None


class ClaimUserOut(BaseModel):
    id: str
    store: str
    brand_slug: str
    order_date: str
    click_id: str
    order_id: str
    order_amount: float
    product_name: str
    screenshot_url: str
    status: str
    is_duplicate: bool
    click_matched: bool
    created_at: str


class ClaimActionIn(BaseModel):
    admin_notes: str = Field(default="", max_length=1000)


def parse_order_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, "Enter a valid order date")
    if parsed > datetime.now(timezone.utc).date():
        raise HTTPException(422, "Order date cannot be in the future")
    return parsed


def click_window(value: date) -> tuple[str, str]:
    start = datetime.combine(value - timedelta(days=1), time.min, tzinfo=timezone.utc)
    end = datetime.combine(value + timedelta(days=2), time.min, tzinfo=timezone.utc)
    return start.isoformat(), end.isoformat()


def valid_image(ext: str, data: bytes) -> bool:
    if ext == "png":
        return (len(data) >= 45 and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR"
                and data[-8:-4] == b"IEND")
    if ext == "jpg":
        return len(data) >= 16 and data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")
    return (len(data) >= 16 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
            and int.from_bytes(data[4:8], "little") + 8 == len(data))


def storage_error(exc: Exception) -> HTTPException:
    code = getattr(getattr(exc, "response", None), "status_code", None)
    message = {402: "Storage is out of credits, try again later", 439: "Storage quota reached",
               403: "File storage is turned off for this account"}.get(code, "Could not store the screenshot, try again")
    return HTTPException(503, message)


def build_claims_router(db, current_user, rbac) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/wallet/order-claims/brands", response_model=list[ClaimBrandOut])
    async def claim_brands(user=Depends(current_user)):
        return await db.brands.find(
            {"active": True, "deleted": {"$ne": True}, "cashback_pct": {"$gt": 0}},
            {"_id": 0, "slug": 1, "name": 1},
        ).sort("name", ASCENDING).to_list(500)

    @router.get("/wallet/order-claims/clicks", response_model=ClickOptionsOut)
    async def matching_clicks(brand_slug: str, order_date: str, user=Depends(current_user)):
        parsed = parse_order_date(order_date)
        brand = await db.brands.find_one(
            {"slug": brand_slug, "active": True, "deleted": {"$ne": True}, "cashback_pct": {"$gt": 0}},
            {"_id": 0, "slug": 1},
        )
        if not brand:
            raise HTTPException(404, "Cashback store not found")
        start, end = click_window(parsed)
        clicks = await db.clicks.find(
            {"user_id": user["user_id"], "brand_slug": brand_slug, "timestamp": {"$gte": start, "$lt": end}},
            {"_id": 0, "click_id": 1, "timestamp": 1, "status": 1},
        ).sort("timestamp", DESCENDING).to_list(100)
        message = "Choose the click that led to this order." if clicks else "No matching tracked click was found within one day of this order date."
        return ClickOptionsOut(clicks=clicks, message=message)

    @router.post("/wallet/order-claims", response_model=ClaimUserOut)
    async def add_claim(
        brand_slug: str = Form(...), order_date: str = Form(...), click_id: str = Form(...),
        order_id: str = Form(...), order_amount: float = Form(...), product_name: str = Form(...),
        screenshot: UploadFile = File(...), user=Depends(current_user),
    ):
        parsed = parse_order_date(order_date)
        order_id = order_id.strip()
        product_name = product_name.strip()
        if not re.fullmatch(r"[A-Za-z0-9_./-]{4,60}", order_id):
            raise HTTPException(422, "Order ID contains unsupported characters")
        if not 0 < order_amount <= 1000000:
            raise HTTPException(422, "Enter a valid order amount")
        if not 2 <= len(product_name) <= 120:
            raise HTTPException(422, "Enter the product name")
        brand = await db.brands.find_one(
            {"slug": brand_slug, "active": True, "deleted": {"$ne": True}, "cashback_pct": {"$gt": 0}},
            {"_id": 0, "slug": 1, "name": 1},
        )
        if not brand:
            raise HTTPException(404, "Cashback store not found")
        start, end = click_window(parsed)
        click = await db.clicks.find_one(
            {"click_id": click_id, "user_id": user["user_id"], "brand_slug": brand_slug,
             "timestamp": {"$gte": start, "$lt": end}},
            {"_id": 0, "click_id": 1},
        )
        if not click:
            raise HTTPException(400, "Choose a matching tracked click for this store and order date")
        ext = CLAIM_IMAGE_TYPES.get(screenshot.content_type or "")
        if not ext:
            raise HTTPException(400, "Upload a PNG, JPG or WEBP screenshot")
        image = await screenshot.read(CLAIM_IMAGE_MAX_BYTES + 1)
        if len(image) > CLAIM_IMAGE_MAX_BYTES:
            raise HTTPException(413, "Screenshot must be under 5 MB")
        if not valid_image(ext, image):
            raise HTTPException(400, "The uploaded screenshot is not a valid image")
        normalized = order_id.upper()
        duplicate = await db.order_claims.find_one(
            {"$or": [{"order_id_normalized": normalized}, {"order_id": order_id}]}, {"_id": 0, "id": 1})
        claim_id = str(uuid.uuid4())
        path = f"{APP_NAME}/claims/{user['user_id']}/{claim_id}.{ext}"
        try:
            await run_in_threadpool(put_object, path, image, screenshot.content_type)
        except (requests.RequestException, RuntimeError) as exc:
            raise storage_error(exc)
        doc = {
            "id": claim_id, "store": brand["name"], "brand_slug": brand["slug"], "order_date": parsed.isoformat(),
            "click_id": click_id, "order_id": order_id, "order_id_normalized": normalized,
            "order_amount": float(order_amount), "product_name": product_name,
            "screenshot_path": path, "screenshot_content_type": screenshot.content_type,
            "screenshot_url": f"/api/order-claims/{claim_id}/screenshot",
            "user_id": user["user_id"], "user_phone": user["phone"], "status": "Under review",
            "is_duplicate": bool(duplicate), "duplicate_claim_id": duplicate.get("id") if duplicate else None,
            "click_matched": True, "admin_notes": "", "created_at": now_iso(),
        }
        await db.order_claims.insert_one(doc.copy())
        return ClaimUserOut(**doc)

    @router.get("/order-claims/{claim_id}/screenshot")
    async def claim_screenshot(claim_id: str, user=Depends(current_user)):
        claim = await db.order_claims.find_one({"id": claim_id}, {"_id": 0, "user_id": 1, "screenshot_path": 1,
                                                                      "screenshot_content_type": 1})
        if not claim or not claim.get("screenshot_path"):
            raise HTTPException(404, "Screenshot not found")
        if claim.get("user_id") != user["user_id"] and not await rbac.allows(user, "claims", "view"):
            raise HTTPException(404, "Screenshot not found")
        try:
            data, _ = await run_in_threadpool(get_object, claim["screenshot_path"])
        except (requests.RequestException, RuntimeError) as exc:
            raise storage_error(exc)
        return Response(content=data, media_type=claim["screenshot_content_type"], headers={
            "Cache-Control": "private, no-store, no-cache, max-age=0, must-revalidate",
            "Surrogate-Control": "no-store", "Pragma": "no-cache", "Expires": "0", "Vary": "Authorization",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        })

    @router.get("/admin/order-claims", response_model=list[ClaimOut])
    async def admin_claims(status: Optional[str] = None, user=Depends(rbac.require("claims", "view"))):
        query = {"status": status} if status else {}
        return await db.order_claims.find(
            query, {"_id": 0, "order_id_normalized": 0, "screenshot_path": 0, "screenshot_content_type": 0,
                    "duplicate_claim_id": 0},
        ).sort("created_at", DESCENDING).to_list(500)

    @router.post("/admin/order-claims/{claim_id}/{action}", response_model=ClaimOut)
    async def act_claim(claim_id: str, action: str, body: Optional[ClaimActionIn] = None,
                        user=Depends(rbac.require("claims", "edit"))):
        status = {"approve": "Approved", "reject": "Rejected"}.get(action)
        if not status:
            raise HTTPException(400, "Unknown action")
        notes = ((body.admin_notes if body else "") or "").strip()
        doc = await db.order_claims.find_one_and_update(
            {"id": claim_id, "status": "Under review"},
            {"$set": {"status": status, "admin_notes": notes, "reviewed_at": now_iso(),
                      "reviewed_by": user["user_id"]}},
            projection={"_id": 0, "order_id_normalized": 0, "screenshot_path": 0,
                        "screenshot_content_type": 0, "duplicate_claim_id": 0},
            return_document=ReturnDocument.AFTER,
        )
        if doc:
            return doc
        if not await db.order_claims.find_one({"id": claim_id}, {"_id": 1}):
            raise HTTPException(404, "Claim not found")
        raise HTTPException(409, "This claim was already reviewed")

    return router