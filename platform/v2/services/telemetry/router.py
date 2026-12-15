"""
Telemetry Service  —  /query  (legacy endpoint kept identical for frontend)
                   and /api/installations/<id>/telemetry/* (new REST endpoints)

The original Flask /query endpoint is fully replicated so the frontend HTML
pages don't need any changes.
"""
import json, logging
from datetime import datetime, date, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from v2.shared.db import get_pool
from v2.services.auth.router import get_current_user

log = logging.getLogger("telemetry")
router = APIRouter()


# ─── helpers ────────────────────────────────────────────────────────────────

def _float(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


async def _get_config():
    """Return price config from env (replaces config.yml)."""
    import os
    return {
        "price_per_grid_kwh":     float(os.getenv("PRICE_PER_KWH",     "0.341")),
        "revenue_per_fed_in_kwh": float(os.getenv("REVENUE_PER_FED_IN", "0.115")),
    }


async def _ensure_install_access(installation_id: int, user: dict):
    """Non-admin users can only query their own installations."""
    if user["role"] == "ADMIN":
        return
    pool = await get_pool()
    row = await pool.fetchrow(
        "SELECT 1 FROM installations.installations WHERE id=$1 AND owner_user_id=$2",
        installation_id, user["id"])
    if not row:
        raise HTTPException(403, "Access denied to this installation")


# ─── Legacy /query endpoint (used by installation_monitor.html) ─────────────

@router.get("/query")
async def legacy_query(
    type: str = Query(...),
    inst_id: Optional[int] = Query(None),
    table: Optional[str] = Query(None),
    date: Optional[str] = Query(None),
    h:    Optional[str] = Query(None),
):
    """
    Exact replica of the Flask /query endpoint.
    Returns the same JSON shapes so installation_monitor.html works without changes.
    """
    if inst_id is None:
        raise HTTPException(400, "inst_id is required")

    pool = await get_pool()
    cfg  = await _get_config()

    try:
        if type == "current":
            return await _query_current(pool, inst_id, cfg)

        elif type == "dates":
            return await _query_dates(pool, inst_id)

        elif type == "historical":
            if not table or not date:
                raise HTTPException(400, "table and date are required for historical")
            return await _query_historical(pool, inst_id, table, date, cfg)

        elif type == "real_time":
            hours = int(h or 24)
            return await _query_realtime(pool, inst_id, hours)

        elif type == "days_in_month":
            return await _query_agg_detail(pool, inst_id, "day", date or "")

        elif type == "months_in_year":
            return await _query_agg_detail(pool, inst_id, "month", date or "")

        elif type == "years_in_all_time":
            return await _query_agg_detail(pool, inst_id, "year", "")

        elif type == "statistics":
            return await _query_statistics(pool, inst_id, cfg)

        else:
            raise HTTPException(400, f"Unknown query type: {type}")

    except HTTPException:
        raise
    except Exception as e:
        log.exception(f"query error inst={inst_id} type={type}")
        return {"state": "error"}


async def _agg_row(pool, inst_id: int, period_type: str, period_key: str) -> Optional[dict]:
    return await pool.fetchrow(
        "SELECT * FROM telemetry.aggregates WHERE installation_id=$1 AND period_type=$2 AND period_key=$3",
        inst_id, period_type, period_key)


async def _latest_reading(pool, inst_id: int):
    return await pool.fetchrow(
        "SELECT * FROM telemetry.readings WHERE installation_id=$1 ORDER BY ts DESC LIMIT 1",
        inst_id)


async def _query_current(pool, inst_id: int, cfg: dict) -> dict:
    reading = await _latest_reading(pool, inst_id)
    if not reading:
        return {"state": "error"}

    all_time = await _agg_row(pool, inst_id, "all_time", "all_time")
    produced_total  = _float(all_time["produced_b"])  - _float(all_time["produced_a"])  if all_time else 0
    consumed_total  = _float(all_time["consumed_b"])  - _float(all_time["consumed_a"])  if all_time else 0
    fed_in_total    = _float(all_time["fed_in_b"])    - _float(all_time["fed_in_a"])    if all_time else 0

    today_key = str(datetime.utcnow().date())
    today_row = await _agg_row(pool, inst_id, "day", today_key)
    produced_today = max(0.0, _float(today_row["produced_b"]) - _float(today_row["produced_a"])) if today_row else 0
    consumed_today = max(0.0, _float(today_row["consumed_b"]) - _float(today_row["consumed_a"])) if today_row else 0
    fed_in_today   = max(0.0, _float(today_row["fed_in_b"])   - _float(today_row["fed_in_a"]))   if today_row else 0

    price   = cfg["price_per_grid_kwh"]
    revenue = cfg["revenue_per_fed_in_kwh"]

    def autarky(produced, fed_in, consumed):
        self = produced - fed_in
        grid = consumed - self
        total = self + grid
        return (self / total * 100.0) if total > 0 else 100.0

    return {
        "state": "ok",
        "currently_produced_w":       _float(reading["produced"])      * 1000,
        "currently_consumed_grid_w":  _float(reading["consumed_grid"]) * 1000,
        "currently_consumed_pv_w":    _float(reading["consumed_pv"])   * 1000,
        "currently_consumed_total_w": _float(reading["consumed_total"])* 1000,
        "currently_fed_in_w":         _float(reading["fed_in"])        * 1000,
        "all_time_produced_kwh":  produced_total,
        "all_time_consumed_kwh":  consumed_total,
        "all_time_fed_in_kwh":    fed_in_total,
        "all_time_earned":        fed_in_total * revenue + (produced_total - fed_in_total) * (price - revenue),
        "all_time_autarky":       autarky(produced_total, fed_in_total, consumed_total),
        "today_produced_kwh":     produced_today,
        "today_consumed_kwh":     consumed_today,
        "today_fed_in_kwh":       fed_in_today,
        "today_earned":           fed_in_today * revenue + (produced_today - fed_in_today) * (price - revenue),
        "today_autarky":          autarky(produced_today, fed_in_today, consumed_today),
    }


async def _query_dates(pool, inst_id: int) -> dict:
    row = await pool.fetchrow(
        "SELECT MIN(period_key) AS year_min FROM telemetry.aggregates "
        "WHERE installation_id=$1 AND period_type='year'", inst_id)
    return {
        "state": "ok",
        "year_min": row["year_min"] if row else str(datetime.utcnow().year),
        "year_max": datetime.utcnow().year,
    }


async def _query_historical(pool, inst_id: int, table: str, search_date: str, cfg: dict) -> dict:
    period_map = {"days": "day", "months": "month", "years": "year", "all_time": "all_time"}
    period_type = period_map.get(table)
    if not period_type:
        return {"state": "error"}
    row = await _agg_row(pool, inst_id, period_type, search_date)
    if not row:
        return {"state": "nodata"}

    produced   = _float(row["produced_b"])  - _float(row["produced_a"])
    consumed   = _float(row["consumed_b"])  - _float(row["consumed_a"])
    fed_in     = _float(row["fed_in_b"])    - _float(row["fed_in_a"])
    self_used  = produced - fed_in
    from_grid  = consumed - self_used
    total      = self_used + from_grid

    price   = cfg["price_per_grid_kwh"]
    revenue = cfg["revenue_per_fed_in_kwh"]

    # High-res data (for day queries)
    high_res = ""
    if table == "days":
        ts_start = datetime.strptime(search_date, "%Y-%m-%d")
        ts_end   = ts_start + timedelta(days=1)
        readings = await pool.fetch(
            "SELECT ts, produced, fed_in FROM telemetry.readings "
            "WHERE installation_id=$1 AND ts>=$2 AND ts<$3 ORDER BY ts",
            inst_id, ts_start, ts_end)
        if readings:
            parts = [f'["{r["ts"].strftime("%H:%M")}",'
                     f'{round(_float(r["produced"]),3)},'
                     f'{round(_float(r["produced"]) - _float(r["fed_in"]),3)},'
                     f'{round(_float(r["fed_in"]),3)}]' for r in readings]
            high_res = "[" + ",".join(parts) + "]"

    return {
        "state":                 "ok",
        "produced_kwh":          produced,
        "consumed_total_kwh":    consumed,
        "consumed_from_pv_kwh":  self_used,
        "consumed_from_grid_kwh":from_grid,
        "consumed_from_pv_percent":  (self_used / total * 100) if total > 0 else 100.0,
        "consumed_from_grid_percent":(from_grid / total * 100) if total > 0 else 0.0,
        "usage_fed_in_kwh":          fed_in,
        "usage_self_consumed_kwh":   self_used,
        "usage_fed_in_percent":      (fed_in / produced * 100) if produced > 0 else 0.0,
        "usage_self_consumed_percent": (self_used / produced * 100) if produced > 0 else 100.0,
        "earned_feedin":  fed_in   * revenue,
        "earned_savings": self_used * (price - revenue),
        "earned_total":   fed_in   * revenue + self_used * (price - revenue),
        "autarky":        (self_used / total * 100) if total > 0 else 100.0,
        "high_res":       high_res,
    }


async def _query_realtime(pool, inst_id: int, hours: int) -> list:
    limit  = min(hours * 60, 1440)
    rows   = await pool.fetch(
        "SELECT ts, produced, consumed_total, fed_in FROM telemetry.readings "
        "WHERE installation_id=$1 ORDER BY ts DESC LIMIT $2",
        inst_id, limit)
    return [[r["ts"].strftime("%H:%M"), _float(r["produced"]),
             _float(r["consumed_total"]), _float(r["fed_in"])] for r in rows]


async def _query_agg_detail(pool, inst_id: int, period_type: str, prefix: str) -> list:
    if prefix:
        rows = await pool.fetch(
            "SELECT * FROM telemetry.aggregates "
            "WHERE installation_id=$1 AND period_type=$2 AND period_key LIKE $3 ORDER BY period_key",
            inst_id, period_type, prefix + "%")
    else:
        rows = await pool.fetch(
            "SELECT * FROM telemetry.aggregates "
            "WHERE installation_id=$1 AND period_type=$2 ORDER BY period_key",
            inst_id, period_type)
    result = []
    for r in rows:
        produced = _float(r["produced_b"]) - _float(r["produced_a"])
        consumed = _float(r["consumed_b"]) - _float(r["consumed_a"])
        fed_in   = _float(r["fed_in_b"])   - _float(r["fed_in_a"])
        result.append({
            "date":              r["period_key"],
            "produced_self":     produced - fed_in,
            "produced_feed_in":  fed_in,
            "consumed_from_pv":  produced - fed_in,
            "consumed_from_grid":consumed - (produced - fed_in),
        })
    return result


async def _query_statistics(pool, inst_id: int, cfg: dict) -> dict:
    inst_row = await pool.fetchrow(
        "SELECT installation_date FROM installations.installations WHERE id=$1", inst_id)
    start_date = None
    if inst_row and inst_row["installation_date"]:
        try:
            start_date = inst_row["installation_date"]
        except Exception:
            pass
    if start_date is None:
        start_date = datetime.utcnow().date() - timedelta(days=365)

    num_days = max(1, (datetime.utcnow().date() - start_date).days)

    all_time = await _agg_row(pool, inst_id, "all_time", "all_time")
    total_kwh = (_float(all_time["produced_b"]) - _float(all_time["produced_a"])) if all_time else 0

    best_day = await pool.fetchrow(
        "SELECT period_key, (produced_b-produced_a) AS kwh FROM telemetry.aggregates "
        "WHERE installation_id=$1 AND period_type='day' ORDER BY kwh DESC LIMIT 1", inst_id)
    best_month = await pool.fetchrow(
        "SELECT period_key, (produced_b-produced_a) AS kwh FROM telemetry.aggregates "
        "WHERE installation_id=$1 AND period_type='month' ORDER BY kwh DESC LIMIT 1", inst_id)
    best_year = await pool.fetchrow(
        "SELECT period_key, (produced_b-produced_a) AS kwh FROM telemetry.aggregates "
        "WHERE installation_id=$1 AND period_type='year' ORDER BY kwh DESC LIMIT 1", inst_id)
    hs = await pool.fetchrow(
        "SELECT value, recorded_on FROM telemetry.highscores WHERE installation_id=$1 AND type='production'",
        inst_id)

    return {
        "state":                      "ok",
        "start_of_operation":         str(start_date),
        "days_of_operation":          num_days,
        "average_daily_production_kwh":total_kwh / num_days,
        "best_day_date":              best_day["period_key"]  if best_day  else "N/A",
        "best_day_production_kwh":    _float(best_day["kwh"]) if best_day  else 0,
        "best_month_date":            best_month["period_key"] if best_month else "N/A",
        "best_month_production_kwh":  _float(best_month["kwh"])if best_month else 0,
        "best_year_date":             best_year["period_key"]  if best_year  else "N/A",
        "best_year_production_kwh":   _float(best_year["kwh"]) if best_year  else 0,
        "highest_production_w":       _float(hs["value"]) * 1000 if hs else 0,
        "highest_production_date":    str(hs["recorded_on"]) if hs else "N/A",
    }


# ─── Internal write endpoint (used by Grabber) ──────────────────────────────

class TelemetryWrite(BaseModel):
    installation_id: int
    produced:        float = 0.0
    consumed_grid:   float = 0.0
    consumed_pv:     float = 0.0
    consumed_total:  float = 0.0
    fed_in:          float = 0.0
    # aggregates
    total_produced_kwh: float = 0.0
    total_consumed_kwh: float = 0.0
    total_fed_in_kwh:   float = 0.0
    current_produced_kw: float = 0.0


@router.post("/api/telemetry/ingest", include_in_schema=False)
async def ingest(body: TelemetryWrite, request: Request):
    """Internal endpoint called by the grabber service to write telemetry."""
    # Validate internal secret
    secret = request.headers.get("X-Internal-Token", "")
    import os
    if secret != os.getenv("INTERNAL_TOKEN", "lambdacast-internal"):
        raise HTTPException(403, "Invalid internal token")

    pool = await get_pool()
    inst_id = body.installation_id
    now = datetime.utcnow()

    # Write realtime reading
    await pool.execute("""
        INSERT INTO telemetry.readings
            (installation_id, ts, produced, consumed_grid, consumed_pv, consumed_total, fed_in)
        VALUES ($1,$2,$3,$4,$5,$6,$7)
    """, inst_id, now, body.produced, body.consumed_grid, body.consumed_pv,
        body.consumed_total, body.fed_in)

    # Update aggregates
    day_key   = now.strftime("%Y-%m-%d")
    month_key = now.strftime("%Y-%m")
    year_key  = now.strftime("%Y")
    for (period_type, period_key) in [("day",day_key),("month",month_key),("year",year_key),("all_time","all_time")]:
        existing = await pool.fetchrow(
            "SELECT * FROM telemetry.aggregates WHERE installation_id=$1 AND period_type=$2 AND period_key=$3",
            inst_id, period_type, period_key)
        if not existing:
            await pool.execute("""
                INSERT INTO telemetry.aggregates
                    (installation_id, period_type, period_key,
                     produced_a, produced_b, consumed_a, consumed_b, fed_in_a, fed_in_b)
                VALUES ($1,$2,$3,$4,$4,$5,$5,$6,$6)
            """, inst_id, period_type, period_key,
                body.total_produced_kwh, body.total_consumed_kwh, body.total_fed_in_kwh)
        else:
            if period_type != "all_time" and _float(existing["produced_a"]) == 0 and body.total_produced_kwh > 0:
                await pool.execute("""
                    UPDATE telemetry.aggregates SET
                        produced_a=$4, produced_b=$4, consumed_a=$5, consumed_b=$5,
                        fed_in_a=$6, fed_in_b=$6
                    WHERE installation_id=$1 AND period_type=$2 AND period_key=$3
                """, inst_id, period_type, period_key,
                    body.total_produced_kwh, body.total_consumed_kwh, body.total_fed_in_kwh)
            else:
                await pool.execute("""
                    UPDATE telemetry.aggregates SET
                        produced_b=$4, consumed_b=$5, fed_in_b=$6
                    WHERE installation_id=$1 AND period_type=$2 AND period_key=$3
                """, inst_id, period_type, period_key,
                    body.total_produced_kwh, body.total_consumed_kwh, body.total_fed_in_kwh)

    # Update highscores
    hs = await pool.fetchrow(
        "SELECT value FROM telemetry.highscores WHERE installation_id=$1 AND type='production'", inst_id)
    if not hs:
        await pool.execute("""
            INSERT INTO telemetry.highscores (installation_id, type, value, recorded_on)
            VALUES ($1,'production',$2,$3)
        """, inst_id, body.current_produced_kw, now.date())
    elif body.current_produced_kw > _float(hs["value"]):
        await pool.execute("""
            UPDATE telemetry.highscores SET value=$2, recorded_on=$3
            WHERE installation_id=$1 AND type='production'
        """, inst_id, body.current_produced_kw, now.date())

    # Prune real-time table to keep only last 1440 rows per installation
    await pool.execute("""
        DELETE FROM telemetry.readings WHERE id IN (
            SELECT id FROM telemetry.readings
            WHERE installation_id=$1
            ORDER BY ts DESC
            OFFSET 1440
        )
    """, inst_id)

    return {"ok": True}
