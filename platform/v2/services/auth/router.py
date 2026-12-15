"""
Auth Service  —  /api/auth/*  and  /api/admin/users,organizations
Replicates Flask auth_routes + user_routes, using PostgreSQL.
"""
import hashlib, hmac, base64, json, logging, os, time, uuid
from datetime import datetime, timezone
from functools import wraps
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr
from werkzeug.security import generate_password_hash, check_password_hash

from v2.shared.db import get_pool

log = logging.getLogger("auth")

router = APIRouter()

# ─── JWT helpers (HS256, no third-party library) ─────────────────────────────

_SECRET = os.getenv("SUNALYZER_SECRET_KEY", "sunalyzer-change-me-in-production").encode()
_TTL    = int(os.getenv("TOKEN_LIFETIME_S", 86400))


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64d(s: str) -> bytes:
    s += "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s)


def create_token(user_id: int, role: str) -> str:
    hdr = _b64u(b'{"alg":"HS256","typ":"JWT"}')
    now = int(time.time())
    pay = _b64u(json.dumps({"sub": user_id, "role": role,
                             "iat": now, "exp": now + _TTL}).encode())
    sig = _b64u(hmac.new(_SECRET, f"{hdr}.{pay}".encode(), hashlib.sha256).digest())
    return f"{hdr}.{pay}.{sig}"


def decode_token(token: str) -> dict:
    try:
        hdr, pay, sig = token.split(".")
    except ValueError:
        raise HTTPException(401, "Malformed token")
    expected = _b64u(hmac.new(_SECRET, f"{hdr}.{pay}".encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(401, "Invalid token signature")
    try:
        payload = json.loads(_b64d(pay))
    except Exception:
        raise HTTPException(401, "Cannot decode token")
    if payload.get("exp", 0) <= int(time.time()):
        raise HTTPException(401, "Token has expired")
    return payload


async def get_current_user(request: Request) -> dict:
    """Extract & validate JWT, return user row."""
    token = None
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:]
    if not token:
        token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(401, "Authentication required")
    payload = decode_token(token)
    pool = await get_pool()
    user = await pool.fetchrow("SELECT * FROM auth.users WHERE id=$1", payload["sub"])
    if not user or not user["is_active"]:
        raise HTTPException(401, "User not found or disabled")
    return dict(user)


async def require_admin(request: Request) -> dict:
    user = await get_current_user(request)
    if user["role"] != "ADMIN":
        raise HTTPException(403, "Admin role required")
    return user


# ─── Pydantic schemas ────────────────────────────────────────────────────────

class LoginBody(BaseModel):
    username: str
    password: str

class RegisterBody(BaseModel):
    username: str
    email: str
    password: str
    organization_id: Optional[int] = None

class CreateUserBody(BaseModel):
    username: str
    email: str
    password: str
    role: str = "USER"
    organization_id: Optional[int] = None

class UpdateUserBody(BaseModel):
    role: Optional[str] = None
    is_active: Optional[bool] = None
    organization_id: Optional[int] = None

class ResetPasswordBody(BaseModel):
    password: str

class CreateOrgBody(BaseModel):
    name: str
    address: Optional[str] = None
    country: str = "Tunisia"


def _safe(u) -> dict:
    d = dict(u)
    d.pop("password_hash", None)
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


# ─── Auth endpoints ──────────────────────────────────────────────────────────

@router.post("/api/auth/register", status_code=201)
async def register(body: RegisterBody):
    pool = await get_pool()
    if await pool.fetchrow("SELECT 1 FROM auth.users WHERE username=$1", body.username):
        raise HTTPException(409, "username already taken")
    if await pool.fetchrow("SELECT 1 FROM auth.users WHERE email=$1", body.email.lower()):
        raise HTTPException(409, "email already registered")
    if len(body.password) < 8:
        raise HTTPException(400, "password must be at least 8 characters")
    uid = await pool.fetchval("""
        INSERT INTO auth.users (username, email, password_hash, role, organization_id)
        VALUES ($1,$2,$3,'USER',$4) RETURNING id
    """, body.username, body.email.lower(),
        generate_password_hash(body.password, method="pbkdf2:sha256:260000"),
        body.organization_id)
    return {"message": "Account created", "user_id": uid}


@router.post("/api/auth/login")
async def login(body: LoginBody, response: Response):
    pool = await get_pool()
    user = await pool.fetchrow(
        "SELECT * FROM auth.users WHERE username=$1 OR email=$1",
        body.username.strip())
    if not user or not check_password_hash(user["password_hash"], body.password):
        raise HTTPException(401, "Invalid credentials")
    if not user["is_active"]:
        raise HTTPException(403, "Account is disabled")
    await pool.execute(
        "UPDATE auth.users SET last_login=NOW() WHERE id=$1", user["id"])
    token = create_token(user["id"], user["role"])
    response.set_cookie("access_token", token, httponly=True, samesite="lax", max_age=_TTL)
    return {
        "access_token": token,
        "token_type":   "Bearer",
        "user": {"id": user["id"], "username": user["username"],
                 "email": user["email"], "role": user["role"]},
    }


@router.post("/api/auth/logout")
async def logout(response: Response):
    response.delete_cookie("access_token")
    return {"message": "Logged out"}


@router.get("/api/auth/me")
async def me(request: Request):
    user = await get_current_user(request)
    return _safe(user)


@router.post("/api/auth/validate")
async def validate_token(request: Request):
    """Internal endpoint used by other services / MCP to validate tokens."""
    body = await request.json()
    token = body.get("token", "")
    payload = decode_token(token)   # raises 401 if invalid
    pool = await get_pool()
    user = await pool.fetchrow("SELECT id, username, role, organization_id FROM auth.users WHERE id=$1", payload["sub"])
    if not user or not user:
        raise HTTPException(401, "User not found")
    return {"valid": True, "user_id": user["id"], "username": user["username"],
            "role": user["role"], "organization_id": user["organization_id"]}


# ─── Admin: Users ────────────────────────────────────────────────────────────

@router.get("/api/admin/users")
async def list_users(request: Request):
    await require_admin(request)
    pool = await get_pool()
    rows = await pool.fetch(
        "SELECT id,username,email,role,organization_id,is_active,created_at,last_login "
        "FROM auth.users ORDER BY id")
    return [_safe(r) for r in rows]


@router.post("/api/admin/users", status_code=201)
async def create_user(body: CreateUserBody, request: Request):
    await require_admin(request)
    if body.role not in ("ADMIN", "USER"):
        raise HTTPException(400, "role must be ADMIN or USER")
    if len(body.password) < 8:
        raise HTTPException(400, "password must be at least 8 characters")
    pool = await get_pool()
    if await pool.fetchrow("SELECT 1 FROM auth.users WHERE username=$1", body.username):
        raise HTTPException(409, "Username already taken")
    if await pool.fetchrow("SELECT 1 FROM auth.users WHERE email=$1", body.email.lower()):
        raise HTTPException(409, "Email already registered")
    uid = await pool.fetchval("""
        INSERT INTO auth.users (username, email, password_hash, role, organization_id)
        VALUES ($1,$2,$3,$4,$5) RETURNING id
    """, body.username, body.email.lower(),
        generate_password_hash(body.password, method="pbkdf2:sha256:260000"),
        body.role, body.organization_id)
    return {"message": "User created", "user_id": uid}


@router.get("/api/admin/users/{user_id}")
async def get_user(user_id: int, request: Request):
    await require_admin(request)
    pool = await get_pool()
    u = await pool.fetchrow("SELECT * FROM auth.users WHERE id=$1", user_id)
    if not u:
        raise HTTPException(404, "User not found")
    return _safe(u)


@router.patch("/api/admin/users/{user_id}")
async def update_user(user_id: int, body: UpdateUserBody, request: Request):
    await require_admin(request)
    pool = await get_pool()
    if not await pool.fetchrow("SELECT 1 FROM auth.users WHERE id=$1", user_id):
        raise HTTPException(404, "User not found")
    updates = body.model_dump(exclude_none=True)
    if "role" in updates and updates["role"] not in ("ADMIN","USER"):
        raise HTTPException(400, "role must be ADMIN or USER")
    if updates:
        parts = [f"{k}=${i+2}" for i,k in enumerate(updates)]
        await pool.execute(
            f"UPDATE auth.users SET {','.join(parts)} WHERE id=$1",
            user_id, *updates.values())
    return {"message": "User updated"}


@router.delete("/api/admin/users/{user_id}")
async def disable_user(user_id: int, request: Request):
    caller = await require_admin(request)
    if user_id == caller["id"]:
        raise HTTPException(400, "Cannot disable yourself")
    pool = await get_pool()
    res = await pool.execute("UPDATE auth.users SET is_active=FALSE WHERE id=$1", user_id)
    if res == "UPDATE 0":
        raise HTTPException(404, "User not found")
    return {"message": "User disabled"}


@router.post("/api/admin/users/{user_id}/reset-password")
async def reset_password(user_id: int, body: ResetPasswordBody, request: Request):
    await require_admin(request)
    if len(body.password) < 8:
        raise HTTPException(400, "password must be at least 8 characters")
    pool = await get_pool()
    res = await pool.execute(
        "UPDATE auth.users SET password_hash=$1 WHERE id=$2",
        generate_password_hash(body.password, method="pbkdf2:sha256:260000"), user_id)
    if res == "UPDATE 0":
        raise HTTPException(404, "User not found")
    return {"message": "Password updated"}


# ─── Admin: Organizations ────────────────────────────────────────────────────

@router.get("/api/admin/organizations")
async def list_orgs(request: Request):
    await require_admin(request)
    pool = await get_pool()
    rows = await pool.fetch("SELECT * FROM auth.organizations ORDER BY name")
    return [_safe(r) for r in rows]


@router.post("/api/admin/organizations", status_code=201)
async def create_org(body: CreateOrgBody, request: Request):
    await require_admin(request)
    pool = await get_pool()
    try:
        oid = await pool.fetchval(
            "INSERT INTO auth.organizations (name, address, country) VALUES ($1,$2,$3) RETURNING id",
            body.name, body.address, body.country)
    except Exception:
        raise HTTPException(409, "Organization name already taken")
    return {"message": "Organization created", "id": oid}


@router.get("/api/admin/organizations/{org_id}")
async def get_org(org_id: int, request: Request):
    await require_admin(request)
    pool = await get_pool()
    o = await pool.fetchrow("SELECT * FROM auth.organizations WHERE id=$1", org_id)
    if not o:
        raise HTTPException(404, "Organization not found")
    return _safe(o)
