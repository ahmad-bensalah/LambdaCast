"""
LambdaCast MCP Server
=====================
Exposes solar platform data as MCP tools over HTTP-SSE transport.
Mounted at /mcp/* on the main gateway.

Tools:
  - get_current_production(installation_id)
  - get_realtime_data(installation_id, hours)
  - list_installations()
  - get_installation(installation_id)
  - generate_forecast(installation_id, model, date)
  - get_fleet_statistics()
  - query_telemetry(installation_id, type, date, table)

Authentication: Bearer token OR X-MCP-Token header (service token).
"""
import json, logging, os
from datetime import datetime, timedelta
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from v2.shared.db import get_pool
from v2.services.auth.router import decode_token

log = logging.getLogger("mcp")
router = APIRouter()

MCP_SERVICE_TOKEN = os.getenv("MCP_SERVICE_TOKEN", "")


# ─── Auth ────────────────────────────────────────────────────────────────────

async def _mcp_auth(request: Request) -> dict:
    """Accept user JWT or service MCP token."""
    # Service token (for agent-to-agent calls)
    svc_token = request.headers.get("X-MCP-Token", "")
    if MCP_SERVICE_TOKEN and svc_token == MCP_SERVICE_TOKEN:
        return {"id": 0, "username": "mcp-service", "role": "ADMIN"}

    # User JWT
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else None
    if not token:
        token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(401, "Authentication required")

    payload = decode_token(token)
    pool    = await get_pool()
    user    = await pool.fetchrow("SELECT * FROM auth.users WHERE id=$1", payload["sub"])
    if not user or not user["is_active"]:
        raise HTTPException(401, "User not found or disabled")
    return dict(user)


# ─── Tool registry ───────────────────────────────────────────────────────────

TOOLS = [
    {
        "name":        "get_current_production",
        "description": "Get the most recent power production reading for a solar installation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "installation_id": {"type": "integer", "description": "Installation ID"}
            },
            "required": ["installation_id"]
        }
    },
    {
        "name":        "get_realtime_data",
        "description": "Get rolling real-time production data for the last N hours (max 24).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "installation_id": {"type": "integer"},
                "hours":           {"type": "integer", "default": 1, "maximum": 24}
            },
            "required": ["installation_id"]
        }
    },
    {
        "name":        "list_installations",
        "description": "List all solar installations accessible to the current user.",
        "inputSchema": {"type": "object", "properties": {}}
    },
    {
        "name":        "get_installation",
        "description": "Get detailed metadata for a specific solar installation.",
        "inputSchema": {
            "type": "object",
            "properties": {"installation_id": {"type": "integer"}},
            "required": ["installation_id"]
        }
    },
    {
        "name":        "generate_forecast",
        "description": "Generate an ML-based solar production forecast for a given installation and date.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "installation_id": {"type": "integer"},
                "date":            {"type": "string", "description": "YYYY-MM-DD (default: tomorrow)"},
                "model":           {"type": "string", "description": "Model ID (optional, uses best available)"}
            },
            "required": ["installation_id"]
        }
    },
    {
        "name":        "get_fleet_statistics",
        "description": "Get fleet-wide statistics: total capacity, installation count, etc.",
        "inputSchema": {"type": "object", "properties": {}}
    },
    {
        "name":        "query_telemetry",
        "description": "Query aggregated telemetry data (days/months/years/statistics).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "installation_id": {"type": "integer"},
                "query_type":      {"type": "string", "enum": ["current","statistics","days_in_month","months_in_year","years_in_all_time"]},
                "date":            {"type": "string", "description": "YYYY-MM-DD or YYYY-MM (for aggregates)"}
            },
            "required": ["installation_id", "query_type"]
        }
    },
]


# ─── Tool execution ──────────────────────────────────────────────────────────

async def _execute_tool(name: str, args: dict, user: dict) -> Any:
    pool = await get_pool()
    is_admin = user["role"] == "ADMIN"

    async def _check_install(inst_id: int):
        if is_admin:
            row = await pool.fetchrow("SELECT * FROM installations.installations WHERE id=$1", inst_id)
        else:
            row = await pool.fetchrow(
                "SELECT * FROM installations.installations WHERE id=$1 AND owner_user_id=$2",
                inst_id, user["id"])
        if not row:
            raise HTTPException(404, f"Installation {inst_id} not found")
        return dict(row)

    def _fmt(row) -> dict:
        d = dict(row)
        for k,v in d.items():
            if isinstance(v, datetime):
                d[k] = v.isoformat()
        return d

    # ── get_current_production ─────────────────────────────────────────────
    if name == "get_current_production":
        inst_id = int(args["installation_id"])
        await _check_install(inst_id)
        row = await pool.fetchrow(
            "SELECT * FROM telemetry.readings WHERE installation_id=$1 ORDER BY ts DESC LIMIT 1",
            inst_id)
        if not row:
            return {"error": "No telemetry data found"}
        return _fmt(row)

    # ── get_realtime_data ──────────────────────────────────────────────────
    elif name == "get_realtime_data":
        inst_id = int(args["installation_id"])
        hours   = min(int(args.get("hours", 1)), 24)
        await _check_install(inst_id)
        rows = await pool.fetch(
            "SELECT ts, produced, consumed_total, fed_in FROM telemetry.readings "
            "WHERE installation_id=$1 ORDER BY ts DESC LIMIT $2",
            inst_id, hours * 60)
        return [{"ts": r["ts"].isoformat(),
                 "produced_kw":      float(r["produced"]),
                 "consumed_total_kw":float(r["consumed_total"]),
                 "fed_in_kw":        float(r["fed_in"])} for r in rows]

    # ── list_installations ─────────────────────────────────────────────────
    elif name == "list_installations":
        if is_admin:
            rows = await pool.fetch("SELECT id,name,installed_capacity_kwp,status,latitude,longitude,governorate FROM installations.installations ORDER BY id")
        else:
            rows = await pool.fetch(
                "SELECT id,name,installed_capacity_kwp,status,latitude,longitude,governorate "
                "FROM installations.installations WHERE owner_user_id=$1 ORDER BY id", user["id"])
        return [_fmt(r) for r in rows]

    # ── get_installation ───────────────────────────────────────────────────
    elif name == "get_installation":
        inst_id = int(args["installation_id"])
        return await _check_install(inst_id)

    # ── generate_forecast ──────────────────────────────────────────────────
    elif name == "generate_forecast":
        inst_id = int(args["installation_id"])
        inst    = await _check_install(inst_id)
        date    = args.get("date", (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%d"))
        model   = args.get("model")
        lat     = float(inst.get("latitude")  or 34.73)
        lon     = float(inst.get("longitude") or 10.72)
        cap     = float(inst.get("installed_capacity_kwp") or 0) or None
        import sys, os as _os
        backend = "/app/backend"
        if backend not in sys.path:
            sys.path.insert(0, backend)
        import forecast_service as fs
        try:
            return fs.get_forecast(model_name=model, lat=lat, lon=lon,
                                   target_date=date, capacity_kwp=cap)
        except Exception as e:
            return {"error": str(e)}

    # ── get_fleet_statistics ───────────────────────────────────────────────
    elif name == "get_fleet_statistics":
        if not is_admin:
            # Users get their own stats
            rows = await pool.fetch(
                "SELECT status, COUNT(*) AS cnt, COALESCE(SUM(installed_capacity_kwp),0) AS kwp "
                "FROM installations.installations WHERE owner_user_id=$1 GROUP BY status", user["id"])
        else:
            rows = await pool.fetch(
                "SELECT status, COUNT(*) AS cnt, COALESCE(SUM(installed_capacity_kwp),0) AS kwp "
                "FROM installations.installations GROUP BY status")
        return {
            "total_installations": sum(r["cnt"] for r in rows),
            "total_capacity_kwp":  round(sum(float(r["kwp"]) for r in rows), 3),
            "by_status": {r["status"]: r["cnt"] for r in rows},
        }

    # ── query_telemetry ────────────────────────────────────────────────────
    elif name == "query_telemetry":
        inst_id    = int(args["installation_id"])
        query_type = args["query_type"]
        date       = args.get("date", datetime.utcnow().strftime("%Y-%m-%d"))
        await _check_install(inst_id)

        # Delegate to telemetry router helpers
        import v2.services.telemetry.router as tr
        import os
        cfg = {"price_per_grid_kwh": float(os.getenv("PRICE_PER_KWH","0.341")),
               "revenue_per_fed_in_kwh": float(os.getenv("REVENUE_PER_FED_IN","0.115"))}
        if query_type == "current":
            return await tr._query_current(pool, inst_id, cfg)
        elif query_type == "statistics":
            return await tr._query_statistics(pool, inst_id, cfg)
        elif query_type == "days_in_month":
            return await tr._query_agg_detail(pool, inst_id, "day", date)
        elif query_type == "months_in_year":
            return await tr._query_agg_detail(pool, inst_id, "month", date)
        elif query_type == "years_in_all_time":
            return await tr._query_agg_detail(pool, inst_id, "year", "")

    return {"error": f"Unknown tool: {name}"}


# ─── MCP HTTP/SSE endpoints ──────────────────────────────────────────────────

class CallToolRequest(BaseModel):
    name:      str
    arguments: dict = {}


@router.get("/mcp/tools/list")
async def mcp_list_tools(request: Request):
    """MCP tools/list — returns the tool catalog."""
    await _mcp_auth(request)
    return {"tools": TOOLS}


@router.post("/mcp/tools/call")
async def mcp_call_tool(body: CallToolRequest, request: Request):
    """MCP tools/call — execute a tool and return the result."""
    user = await _mcp_auth(request)
    try:
        result = await _execute_tool(body.name, body.arguments, user)
        return {
            "content": [{"type": "text", "text": json.dumps(result, default=str)}],
            "isError": False,
        }
    except HTTPException as e:
        return {
            "content": [{"type": "text", "text": e.detail}],
            "isError": True,
        }
    except Exception as e:
        log.exception(f"Tool error: {body.name}")
        return {
            "content": [{"type": "text", "text": str(e)}],
            "isError": True,
        }


@router.get("/mcp/sse")
async def mcp_sse(request: Request):
    """
    MCP SSE transport endpoint.
    The client sends tool calls as query params: ?tool=<name>&args=<json>
    and receives SSE events back.
    """
    user = await _mcp_auth(request)
    tool_name = request.query_params.get("tool", "")
    args_raw  = request.query_params.get("args", "{}")

    async def event_stream():
        try:
            args   = json.loads(args_raw)
            result = await _execute_tool(tool_name, args, user)
            payload = json.dumps({"type": "result", "content": result}, default=str)
            yield f"data: {payload}\n\n"
        except Exception as e:
            err = json.dumps({"type": "error", "message": str(e)})
            yield f"data: {err}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                              headers={"Cache-Control": "no-cache"})


@router.get("/mcp/info")
async def mcp_info():
    """Public MCP server info — no auth required."""
    return {
        "name":        "LambdaCast",
        "version":     "2.0.0",
        "description": "Solar energy monitoring and forecasting platform",
        "tools":       len(TOOLS),
        "transport":   ["http", "sse"],
        "endpoints": {
            "tools_list":  "/mcp/tools/list",
            "tools_call":  "/mcp/tools/call",
            "sse":         "/mcp/sse",
        }
    }
