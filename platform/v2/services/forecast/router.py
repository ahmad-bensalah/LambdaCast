"""
Forecast Service  —  /api/installations/<id>/forecast*
                  and /api/admin/forecast/models*
Reuses the existing forecast_service.py engine unchanged.
"""
import json, logging, os, re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, UploadFile, File, Form

from v2.services.auth.router import get_current_user, require_admin
from v2.services.installation.router import _get_install

log = logging.getLogger("forecast")
router = APIRouter()

# ─── Model filesystem helpers (same logic as forecast_routes.py) ─────────────

_MODELS_DIR      = os.environ.get(
    "MODELS_DIR",
    os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../models"))
)
_ALLOWED_EXT     = {".pkl", ".joblib"}
_DISABLED_FILE   = os.path.join(_MODELS_DIR, "disabled_models.json")


def _load_disabled() -> set:
    try:
        if os.path.isfile(_DISABLED_FILE):
            with open(_DISABLED_FILE, "r") as f:
                return set(json.load(f).get("disabled", []))
    except Exception:
        pass
    return set()


def _save_disabled(disabled: set):
    os.makedirs(_MODELS_DIR, exist_ok=True)
    with open(_DISABLED_FILE, "w") as f:
        json.dump({"disabled": sorted(disabled)}, f)


def _model_id(filename: str) -> str:
    return os.path.splitext(filename)[0]


def _infer_type(mid: str) -> str:
    m = mid.lower()
    if "xgb" in m:
        return "xgb"
    if "arx" in m or "armax" in m:
        return "arx"
    return "generic"


def _list_models() -> list:
    if not os.path.isdir(_MODELS_DIR):
        return []
    disabled = _load_disabled()
    results  = []
    for fname in sorted(os.listdir(_MODELS_DIR)):
        ext = os.path.splitext(fname)[1].lower()
        if ext not in _ALLOWED_EXT:
            continue
        full   = os.path.join(_MODELS_DIR, fname)
        mid    = _model_id(fname)
        stat   = os.stat(full)
        results.append({
            "id":          mid,
            "filename":    fname,
            "label":       mid,
            "type":        _infer_type(mid),
            "size_kb":     round(stat.st_size / 1024, 1),
            "uploaded_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "enabled":     mid not in disabled,
        })
    return results


# ─── Forecast engine (reuses existing backend code) ──────────────────────────

def _run_forecast(model_name: Optional[str], lat: float, lon: float,
                  target_date: Optional[str], capacity_kwp: Optional[float]) -> dict:
    import sys, os as _os
    # Add backend to path so forecast_service can import iqair_service
    backend_dir = "/app/backend"
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    import importlib
    # Force reimport if module was previously cached with wrong path
    for mod in ["forecast_service", "iqair_service"]:
        if mod in sys.modules:
            pass  # already loaded fine
    import forecast_service as fs
    return fs.get_forecast(
        model_name=model_name, lat=lat, lon=lon,
        target_date=target_date, capacity_kwp=capacity_kwp)


# ─── Endpoints: models (admin) ───────────────────────────────────────────────

@router.get("/api/admin/forecast/models")
async def list_models(request: Request):
    await require_admin(request)
    return {"models": _list_models()}


@router.post("/api/admin/forecast/models", status_code=201)
async def upload_model(
    request: Request,
    model_file:  UploadFile = File(...),
    model_name:  Optional[str] = Form(None),
    overwrite:   Optional[str] = Form("false"),
):
    await require_admin(request)
    ext = os.path.splitext(model_file.filename)[1].lower()
    if ext not in _ALLOWED_EXT:
        raise HTTPException(400, f"Only .pkl and .joblib files allowed")

    if model_name:
        safe_stem = re.sub(r"[^\w\-]", "_", model_name.strip())
    else:
        safe_stem = re.sub(r"[^\w\-]", "_", os.path.splitext(model_file.filename)[0])
    dest_name = safe_stem + ext
    dest_path = os.path.join(_MODELS_DIR, dest_name)

    if os.path.exists(dest_path) and overwrite.lower() not in ("1","true","yes"):
        raise HTTPException(409, f"Model '{dest_name}' already exists. Send overwrite=true to replace.")

    os.makedirs(_MODELS_DIR, exist_ok=True)
    content = await model_file.read()
    with open(dest_path, "wb") as f:
        f.write(content)

    # Evict from in-memory model cache
    try:
        import sys, os as _os
        backend_dir = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "../../../../backend"))
        if backend_dir in sys.path:
            import forecast_service as fs
            fs._loaded_models.pop(_model_id(dest_name), None)
    except Exception:
        pass

    mid   = _model_id(dest_name)
    size  = round(os.path.getsize(dest_path) / 1024, 1)
    return {"message": "Model uploaded", "id": mid, "filename": dest_name,
            "type": _infer_type(mid), "size_kb": size}


@router.patch("/api/admin/forecast/models/{model_id}/disable")
async def disable_model(model_id: str, request: Request):
    await require_admin(request)
    exists = any(os.path.isfile(os.path.join(_MODELS_DIR, model_id + ext)) for ext in _ALLOWED_EXT)
    if not exists:
        raise HTTPException(404, f"Model '{model_id}' not found")
    d = _load_disabled(); d.add(model_id); _save_disabled(d)
    return {"message": f"Model '{model_id}' disabled", "enabled": False}


@router.patch("/api/admin/forecast/models/{model_id}/enable")
async def enable_model(model_id: str, request: Request):
    await require_admin(request)
    exists = any(os.path.isfile(os.path.join(_MODELS_DIR, model_id + ext)) for ext in _ALLOWED_EXT)
    if not exists:
        raise HTTPException(404, f"Model '{model_id}' not found")
    d = _load_disabled(); d.discard(model_id); _save_disabled(d)
    return {"message": f"Model '{model_id}' enabled", "enabled": True}


@router.delete("/api/admin/forecast/models/{model_id}")
async def delete_model(model_id: str, request: Request):
    await require_admin(request)
    target = None
    for ext in _ALLOWED_EXT:
        cand = os.path.join(_MODELS_DIR, model_id + ext)
        if os.path.isfile(cand):
            target = cand; break
    if not target:
        raise HTTPException(404, f"Model '{model_id}' not found")
    os.remove(target)
    d = _load_disabled(); d.discard(model_id); _save_disabled(d)
    return {"message": f"Model '{model_id}' deleted"}


# ─── Endpoints: forecast generation ─────────────────────────────────────────

@router.get("/api/installations/forecast/models")
@router.get("/api/installations/{installation_id}/forecast/models")
async def get_forecast_models(request: Request, installation_id: Optional[int] = None):
    await get_current_user(request)
    return {"models": _list_models()}


@router.get("/api/installations/{installation_id}/forecast")
async def get_installation_forecast(
    installation_id: int, request: Request,
    model: Optional[str] = None,
    date:  Optional[str] = None,
):
    user = await get_current_user(request)
    inst = await _get_install(installation_id, user)

    lat  = inst.get("latitude")  or 34.73
    lon  = inst.get("longitude") or 10.72
    cap  = inst.get("installed_capacity_kwp")

    try:
        result = _run_forecast(model, float(lat), float(lon), date, float(cap) if cap else None)
        return result
    except Exception as e:
        log.exception("Forecast generation error")
        raise HTTPException(500, str(e))


@router.get("/api/installations/{installation_id}/aqi")
async def get_aqi(installation_id: int, request: Request):
    user = await get_current_user(request)
    inst = await _get_install(installation_id, user)

    lat = inst.get("latitude")  or 34.73
    lon = inst.get("longitude") or 10.72

    import sys
    backend_dir = "/app/backend"
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    from iqair_service import IQAirService, pm25_to_aqi_us
    svc = IQAirService()
    aqi = svc.get_aqi_us(float(lat), float(lon))
    if aqi is not None:
        return {"aqi_us": aqi, "source": "iqair"}
    return {"aqi_us": pm25_to_aqi_us(15.0), "source": "fallback"}


@router.get("/api/installations/{installation_id}/forecast-input")
async def get_forecast_input(installation_id: int, request: Request):
    user = await get_current_user(request)
    inst = await _get_install(installation_id, user)
    import sys
    backend_dir = "/app/backend"
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    from forecast_interface import ForecastInterface
    payload = ForecastInterface().build_forecast_input(installation=inst)
    return payload
