import logging
import re
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING, IndexModel

from ledger import now_iso


SECTIONS = ("users", "brands", "clicks", "postbacks", "claims", "withdrawals", "gift_cards",
            "content", "reviews", "permissions")
LEVELS = {"none", "view", "edit"}
ROLE_PERMISSION_INDEXES = {
    "role_permissions": [
        IndexModel([("user_id", ASCENDING)], name="user_id", unique=True),
        IndexModel([("updated_at", DESCENDING)], name="updated_at"),
    ],
}


def empty_permissions() -> dict[str, str]:
    return {section: "none" for section in SECTIONS}


def full_permissions() -> dict[str, str]:
    return {section: "edit" for section in SECTIONS}


def normalize_permissions(value: Optional[dict]) -> dict[str, str]:
    source = value or {}
    return {section: source.get(section, "none") if source.get(section, "none") in LEVELS else "none"
            for section in SECTIONS}


async def access_for_user(db, user: dict, super_admin_phone: str) -> dict:
    if user.get("phone") == super_admin_phone:
        return {"role": "super_admin", "is_admin": True, "is_super_admin": True,
                "admin_permissions": full_permissions()}
    record = await db.role_permissions.find_one({"user_id": user.get("user_id")}, {"_id": 0, "permissions": 1})
    permissions = normalize_permissions((record or {}).get("permissions"))
    is_admin = any(permissions[section] in {"view", "edit"} for section in SECTIONS if section != "permissions")
    return {"role": "admin" if is_admin else "user", "is_admin": is_admin, "is_super_admin": False,
            "admin_permissions": permissions}


async def enrich_user_access(db, user: dict, super_admin_phone: str) -> dict:
    user.update(await access_for_user(db, user, super_admin_phone))
    return user


class PermissionMap(BaseModel):
    users: Literal["none", "view", "edit"] = "none"
    brands: Literal["none", "view", "edit"] = "none"
    clicks: Literal["none", "view", "edit"] = "none"
    postbacks: Literal["none", "view", "edit"] = "none"
    claims: Literal["none", "view", "edit"] = "none"
    withdrawals: Literal["none", "view", "edit"] = "none"
    gift_cards: Literal["none", "view", "edit"] = "none"
    content: Literal["none", "view", "edit"] = "none"
    reviews: Literal["none", "view", "edit"] = "none"
    permissions: Literal["none", "view", "edit"] = "none"


class PermissionUpdate(BaseModel):
    identifier: str = Field(min_length=3, max_length=120)
    permissions: PermissionMap


class PermissionRecord(BaseModel):
    user_id: str
    phone: str
    email: str = ""
    name: str = ""
    role: str
    permissions: PermissionMap
    updated_at: Optional[str] = None
    updated_by: Optional[str] = None


class RBAC:
    def __init__(self, db, current_user, super_admin_phone: str):
        self.db = db
        self.current_user = current_user
        self.super_admin_phone = super_admin_phone

    async def allows(self, user: dict, section: str, level: str = "view") -> bool:
        access = await access_for_user(self.db, user, self.super_admin_phone)
        user.update(access)
        if access["is_super_admin"]:
            return True
        actual = access["admin_permissions"].get(section, "none")
        return actual == "edit" or (level == "view" and actual == "view")

    def require(self, section: str, level: str = "view"):
        if section not in SECTIONS or level not in {"view", "edit"}:
            raise ValueError("Unknown admin permission")

        async def dependency(user=Depends(self.current_user)):
            allowed = await self.allows(user, section, level)
            logging.getLogger("admin_access").info("user=%s section=%s level=%s allowed=%s",
                                                   user.get("user_id"), section, level, allowed)
            if not allowed:
                raise HTTPException(403, f"{section.replace('_', ' ').title()} {level} permission required")
            return user
        return dependency

    def any_admin(self):
        async def dependency(user=Depends(self.current_user)):
            user.update(await access_for_user(self.db, user, self.super_admin_phone))
            if not user["is_admin"]:
                raise HTTPException(403, "Admin access required")
            return user
        return dependency

    def super_admin(self):
        async def dependency(user=Depends(self.current_user)):
            user.update(await access_for_user(self.db, user, self.super_admin_phone))
            if not user["is_super_admin"]:
                raise HTTPException(403, "Super admin only")
            return user
        return dependency


async def resolve_user(db, identifier: str) -> Optional[dict]:
    value = identifier.strip()
    digits = re.sub(r"\D", "", value)
    clauses = [{"user_id": value.upper()}, {"email": {"$regex": f"^{re.escape(value)}$", "$options": "i"}}]
    if len(digits) == 10:
        clauses.append({"phone": digits})
    return await db.users.find_one({"$or": clauses}, {"_id": 0})


def build_permissions_router(db, super_admin_user, super_admin_phone: str) -> APIRouter:
    router = APIRouter(prefix="/api/admin")

    def output(user: dict, record: Optional[dict]) -> PermissionRecord:
        is_super = user["phone"] == super_admin_phone
        permissions = full_permissions() if is_super else normalize_permissions((record or {}).get("permissions"))
        return PermissionRecord(user_id=user["user_id"], phone=user["phone"], email=user.get("email", ""),
                                name=user.get("name", ""), role="super_admin" if is_super else (record or {}).get("role", "user"),
                                permissions=PermissionMap(**permissions), updated_at=(record or {}).get("updated_at"),
                                updated_by=(record or {}).get("updated_by"))

    @router.get("/permissions", response_model=list[PermissionRecord])
    async def list_permissions(identifier: Optional[str] = Query(default=None, max_length=120),
                               admin=Depends(super_admin_user)):
        if identifier:
            user = await resolve_user(db, identifier)
            if not user:
                raise HTTPException(404, "User not found")
            record = await db.role_permissions.find_one({"user_id": user["user_id"]}, {"_id": 0})
            return [output(user, record)]
        records = await db.role_permissions.find({}, {"_id": 0}).sort("updated_at", DESCENDING).to_list(500)
        users = []
        for record in records:
            user = await db.users.find_one({"user_id": record["user_id"]}, {"_id": 0})
            if user:
                users.append(output(user, record))
        return users

    @router.put("/permissions", response_model=PermissionRecord)
    async def update_permissions(body: PermissionUpdate, admin=Depends(super_admin_user)):
        user = await resolve_user(db, body.identifier)
        if not user:
            raise HTTPException(404, "User not found")
        if user["phone"] == super_admin_phone:
            raise HTTPException(409, "Super Admin permissions are locked")
        permissions = body.permissions.model_dump()
        is_admin = any(permissions[section] in {"view", "edit"} for section in SECTIONS if section != "permissions")
        record = {"user_id": user["user_id"], "phone": user["phone"], "email": user.get("email", ""),
                  "role": "admin" if is_admin else "user", "permissions": permissions,
                  "updated_at": now_iso(), "updated_by": admin["user_id"]}
        await db.role_permissions.update_one({"user_id": user["user_id"]}, {"$set": record}, upsert=True)
        await db.users.update_one({"user_id": user["user_id"]}, {"$set": {"role": record["role"]}})
        return output(user, record)

    return router