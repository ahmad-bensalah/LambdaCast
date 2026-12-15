"""
Installation Service  —  /api/installations/*  and  /api/admin/installations*
Replicates Flask installation_routes + admin installation endpoints.
"""
import json, logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from v2.shared.db import get_pool
from v2.services.auth.router import get_current_user, require_admin

log = logging.getLogger("installation")
router = APIRouter()

VALID_STATUSES     = {"active", "inactive", "maintenance"}
VALID_TECHNOLOGIES = {"monocrystalline", "polycrystalline", "thin_film", "bifacial"}
DEVICE_REGISTRY    = {
    "iSolarCloud": {
        "label": "iSolarCloud (Sungrow)",
        "params": {
            "bridge_url":       {"label": "Bridge URL",          "required": True,  "default": "http://isolarcloud-bridge:8000"},
            "plant_id":         {"label": "Plant ID",            "required": True,  "default": ""},
            "fetch_interval_s": {"label": "Fetch interval (s)",  "required": False, "default": 60},
        },
    },
    "Fronius": {
        "label": "Fronius Symo/GEN24",
        "params": {
            "host_name": {"label": "Inverter hostname/IP", "required": True,  "default": ""},
            "has_meter": {"label": "Smart Meter present",  "required": True,  "default": True},
        },
    },
    "Sunsynk": {
        "label": "Sunsynk / Deye hybrid",
        "params": {
            "connection":    {"label": "Connection type",            "required": True,  "default": "solarman"},
            "host_name":     {"label": "Logger hostname/IP",         "required": False, "default": ""},
            "logger_serial": {"label": "Logger serial (solarman)",   "required": False, "default": ""},
            "serial_port":   {"label": "Serial port (modbus_rtu)",   "required": False, "default": ""},
        },
    },
    "Dummy": {"label": "Dummy (demo/test)", "params": {}},
}


# ─── helpers ────────────────────────────────────────────────────────────────

def _safe(row) -> dict:
    if row is None:
        return None
    d = dict(row)
    for k, v in d.items():
        if isinstance(v, datetime):
            d[k] = v.isoformat()
        if isinstance(v, dict) and k == "device_params":
            pass  # already dict from JSONB
    return d


async def _get_install(installation_id: int, user: dict) -> dict:
    pool = await get_pool()
    if user["role"] == "ADMIN":
        row = await pool.fetchrow(
            "SELECT * FROM installations.installations WHERE id=$1", installation_id)
    else:
        row = await pool.fetchrow(
            "SELECT * FROM installations.installations WHERE id=$1 AND owner_user_id=$2",
            installation_id, user["id"])
    if not row:
        raise HTTPException(404, "Installation not found")
    return _safe(row)


# ─── Schemas ────────────────────────────────────────────────────────────────

class InstallationCreate(BaseModel):
    name: str
    organization_id: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    address: Optional[str] = None
    city: Optional[str] = None
    governorate: Optional[str] = None
    delegation: Optional[str] = None
    region: Optional[str] = None
    country: str = "Tunisia"
    installed_capacity_kwp: Optional[float] = None
    panel_manufacturer: Optional[str] = None
    panel_model: Optional[str] = None
    panel_technology: Optional[str] = None
    panel_power_wp: Optional[float] = None
    number_of_panels: Optional[int] = None
    tilt: Optional[float] = None
    azimuth: Optional[float] = None
    inverter_manufacturer: Optional[str] = None
    inverter_model: Optional[str] = None
    inverter_capacity_kw: Optional[float] = None
    installation_date: Optional[str] = None
    status: str = "active"
    notes: Optional[str] = None


class DeviceConfig(BaseModel):
    device_type: str
    device_params: dict = {}


# ─── CRUD ───────────────────────────────────────────────────────────────────

@router.get("/api/installations")
async def list_installations(request: Request):
    user = await get_current_user(request)
    pool = await get_pool()
    if user["role"] == "ADMIN":
        rows = await pool.fetch("SELECT * FROM installations.installations ORDER BY id")
    else:
        rows = await pool.fetch(
            "SELECT * FROM installations.installations WHERE owner_user_id=$1 ORDER BY id",
            user["id"])
    return [_safe(r) for r in rows]


@router.post("/api/installations", status_code=201)
async def create_installation(body: InstallationCreate, request: Request):
    user = await get_current_user(request)
    pool = await get_pool()
    iid = await pool.fetchval("""
        INSERT INTO installations.installations
            (name, owner_user_id, organization_id,
             latitude, longitude, address, city, governorate, delegation, region, country,
             installed_capacity_kwp, panel_manufacturer, panel_model, panel_technology,
             panel_power_wp, number_of_panels, tilt, azimuth,
             inverter_manufacturer, inverter_model, inverter_capacity_kw,
             installation_date, status, notes)
        VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20,$21,$22,$23,$24,$25)
        RETURNING id
    """, body.name, user["id"], body.organization_id,
        body.latitude, body.longitude, body.address, body.city,
        body.governorate, body.delegation, body.region, body.country,
        body.installed_capacity_kwp, body.panel_manufacturer, body.panel_model,
        body.panel_technology, body.panel_power_wp, body.number_of_panels,
        body.tilt, body.azimuth, body.inverter_manufacturer, body.inverter_model,
        body.inverter_capacity_kw, body.installation_date, body.status, body.notes)
    return {"message": "Installation created", "id": iid}


@router.get("/api/installations/device-registry")
async def device_registry(request: Request):
    await get_current_user(request)
    return DEVICE_REGISTRY


@router.get("/api/installations/map")
async def map_data(request: Request):
    user = await get_current_user(request)
    pool = await get_pool()
    if user["role"] == "ADMIN":
        rows = await pool.fetch("""
            SELECT i.id, i.name, i.latitude, i.longitude, i.city, i.governorate,
                   i.status, i.installed_capacity_kwp, i.owner_user_id, i.organization_id,
                   u.username AS owner_username
            FROM installations.installations i
            JOIN auth.users u ON u.id = i.owner_user_id
            WHERE i.latitude IS NOT NULL AND i.longitude IS NOT NULL ORDER BY i.id
        """)
    else:
        rows = await pool.fetch("""
            SELECT i.id, i.name, i.latitude, i.longitude, i.city, i.governorate,
                   i.status, i.installed_capacity_kwp, i.owner_user_id, i.organization_id,
                   u.username AS owner_username
            FROM installations.installations i
            JOIN auth.users u ON u.id = i.owner_user_id
            WHERE i.owner_user_id=$1 AND i.latitude IS NOT NULL AND i.longitude IS NOT NULL ORDER BY i.id
        """, user["id"])
    features = [{"type":"Feature",
                 "geometry":{"type":"Point","coordinates":[r["longitude"],r["latitude"]]},
                 "properties":{
                     "id":r["id"],"name":r["name"],"owner_username":r.get("owner_username"),
                     "installed_capacity_kwp":float(r["installed_capacity_kwp"]) if r["installed_capacity_kwp"] else None,
                     "status":r.get("status","active"),"city":r.get("city"),
                     "governorate":r.get("governorate"),"organization_id":r.get("organization_id")}}
                for r in rows]
    return {"type":"FeatureCollection","features":features}


@router.get("/api/installations/{installation_id}")
async def get_installation(installation_id: int, request: Request):
    user = await get_current_user(request)
    return await _get_install(installation_id, user)


@router.patch("/api/installations/{installation_id}")
async def update_installation(installation_id: int, request: Request):
    user = await get_current_user(request)
    inst = await _get_install(installation_id, user)
    data = await request.json()
    allowed = {
        "name","organization_id","latitude","longitude","address","city",
        "governorate","delegation","region","country","installed_capacity_kwp",
        "panel_manufacturer","panel_model","panel_technology","panel_power_wp",
        "number_of_panels","tilt","azimuth","inverter_manufacturer","inverter_model",
        "inverter_capacity_kw","installation_date","status","notes",
    }
    updates = {k:v for k,v in data.items() if k in allowed}
    if not updates:
        return {"message": "No changes"}
    pool = await get_pool()
    parts = [f"{k}=${i+2}" for i,k in enumerate(updates)]
    await pool.execute(
        f"UPDATE installations.installations SET {','.join(parts)}, updated_at=NOW() WHERE id=$1",
        installation_id, *updates.values())
    return {"message": "Installation updated"}


@router.delete("/api/installations/{installation_id}")
async def delete_installation(installation_id: int, request: Request):
    user = await get_current_user(request)
    await _get_install(installation_id, user)
    pool = await get_pool()
    await pool.execute("DELETE FROM installations.installations WHERE id=$1", installation_id)
    return {"message": "Installation deleted"}


# ─── Location ────────────────────────────────────────────────────────────────

@router.get("/api/installations/{installation_id}/location")
async def get_location(installation_id: int, request: Request):
    user = await get_current_user(request)
    inst = await _get_install(installation_id, user)
    return {k: inst.get(k) for k in
            ("id","name","latitude","longitude","address","city",
             "governorate","delegation","region","country")} | {
        "has_coordinates": inst.get("latitude") is not None and inst.get("longitude") is not None
    }


# ─── Device config ────────────────────────────────────────────────────────────

@router.get("/api/installations/{installation_id}/device")
async def get_device(installation_id: int, request: Request):
    user = await get_current_user(request)
    inst = await _get_install(installation_id, user)
    return {
        "installation_id": installation_id,
        "device_type":     inst.get("device_type"),
        "device_params":   inst.get("device_params") or {},
    }


@router.post("/api/installations/{installation_id}/device")
async def set_device(installation_id: int, body: DeviceConfig, request: Request):
    user = await get_current_user(request)
    await _get_install(installation_id, user)
    if body.device_type not in DEVICE_REGISTRY:
        raise HTTPException(400, f"Unknown device_type. Valid: {list(DEVICE_REGISTRY)}")
    schema = DEVICE_REGISTRY[body.device_type]["params"]
    missing = [k for k,v in schema.items() if v["required"] and not body.device_params.get(k)]
    if missing:
        raise HTTPException(400, f"Missing required params: {missing}")
    pool = await get_pool()
    await pool.execute("""
        UPDATE installations.installations
        SET device_type=$1, device_params=$2::jsonb, updated_at=NOW()
        WHERE id=$3
    """, body.device_type, json.dumps(body.device_params), installation_id)
    return {"message": "Device configuration saved", "installation_id": installation_id}


@router.delete("/api/installations/{installation_id}/device")
async def delete_device(installation_id: int, request: Request):
    user = await get_current_user(request)
    await _get_install(installation_id, user)
    pool = await get_pool()
    await pool.execute("""
        UPDATE installations.installations
        SET device_type=NULL, device_params=NULL, updated_at=NOW()
        WHERE id=$1
    """, installation_id)
    return {"message": "Device configuration removed"}


# ─── Admin installation endpoints ────────────────────────────────────────────

@router.get("/api/admin/installations")
async def admin_list(request: Request, governorate: Optional[str]=None,
                     status: Optional[str]=None, org_id: Optional[int]=None):
    await require_admin(request)
    pool = await get_pool()
    rows = await pool.fetch("""
        SELECT i.*, u.username AS owner_username
        FROM installations.installations i
        JOIN auth.users u ON u.id = i.owner_user_id
        ORDER BY i.id
    """)
    result = [_safe(r) for r in rows]
    if governorate:
        result = [r for r in result if (r.get("governorate") or "").lower() == governorate.lower()]
    if status:
        result = [r for r in result if r.get("status") == status]
    if org_id:
        result = [r for r in result if r.get("organization_id") == org_id]
    return result


@router.get("/api/admin/installations/map")
async def admin_map(request: Request, governorate: Optional[str]=None,
                    status: Optional[str]=None, org_id: Optional[int]=None):
    await require_admin(request)
    pool = await get_pool()
    rows = await pool.fetch("""
        SELECT i.id, i.name, i.latitude, i.longitude, i.city, i.governorate,
               i.status, i.installed_capacity_kwp, i.owner_user_id, i.organization_id,
               u.username AS owner_username
        FROM installations.installations i
        JOIN auth.users u ON u.id = i.owner_user_id
        WHERE i.latitude IS NOT NULL AND i.longitude IS NOT NULL ORDER BY i.id
    """)
    result = [dict(r) for r in rows]
    if governorate:
        result = [r for r in result if (r.get("governorate") or "").lower() == governorate.lower()]
    if status:
        result = [r for r in result if r.get("status") == status]
    if org_id:
        result = [r for r in result if r.get("organization_id") == org_id]
    features = [{"type":"Feature",
                 "geometry":{"type":"Point","coordinates":[r["longitude"],r["latitude"]]},
                 "properties":{k:r.get(k) for k in
                     ("id","name","owner_username","installed_capacity_kwp",
                      "status","city","governorate","organization_id")}}
                for r in result]
    return {"type":"FeatureCollection","features":features}


@router.patch("/api/admin/installations/{installation_id}/assign")
async def assign_installation(installation_id: int, request: Request):
    await require_admin(request)
    body = await request.json()
    new_user_id = body.get("user_id")
    if not new_user_id:
        raise HTTPException(400, "user_id is required")
    pool = await get_pool()
    inst = await pool.fetchrow("SELECT 1 FROM installations.installations WHERE id=$1", installation_id)
    if not inst:
        raise HTTPException(404, "Installation not found")
    tgt = await pool.fetchrow("SELECT username, is_active FROM auth.users WHERE id=$1", int(new_user_id))
    if not tgt:
        raise HTTPException(404, "Target user not found")
    if not tgt["is_active"]:
        raise HTTPException(400, "Cannot assign to a disabled user")
    await pool.execute(
        "UPDATE installations.installations SET owner_user_id=$1, updated_at=NOW() WHERE id=$2",
        int(new_user_id), installation_id)
    return {"message": "Installation assigned", "installation_id": installation_id,
            "new_owner_id": new_user_id, "new_owner_username": tgt["username"]}


@router.get("/api/admin/solar-statistics")
async def solar_statistics(request: Request):
    await require_admin(request)
    pool = await get_pool()
    rows = await pool.fetch("""
        SELECT status, COUNT(*) AS cnt, COALESCE(SUM(installed_capacity_kwp),0) AS total_kwp
        FROM installations.installations GROUP BY status
    """)
    total_count = sum(r["cnt"] for r in rows)
    total_kwp   = sum(float(r["total_kwp"]) for r in rows)
    by_status   = {r["status"] or "unknown": r["cnt"] for r in rows}
    n_orgs  = await pool.fetchval("SELECT COUNT(*) FROM auth.organizations")
    n_users = await pool.fetchval("SELECT COUNT(*) FROM auth.users WHERE is_active")
    gov_rows = await pool.fetch("""
        SELECT governorate, COUNT(*) AS cnt, COALESCE(SUM(installed_capacity_kwp),0) AS total_kwp
        FROM installations.installations
        WHERE governorate IS NOT NULL
        GROUP BY governorate ORDER BY cnt DESC
    """)
    return {
        "total_installations": total_count,
        "total_capacity_kwp":  round(total_kwp, 3),
        "by_status": by_status,
        "active_count":      by_status.get("active", 0),
        "maintenance_count": by_status.get("maintenance", 0),
        "inactive_count":    by_status.get("inactive", 0),
        "total_organizations":  n_orgs,
        "total_active_users":   n_users,
        "by_governorate": [{"governorate":r["governorate"],"cnt":r["cnt"],"total_kwp":float(r["total_kwp"])} for r in gov_rows],
    }
