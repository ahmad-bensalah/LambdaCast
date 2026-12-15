"""
LambdaCast v2 — API Gateway
============================
Single FastAPI application that:
  1. Serves static HTML from site/
  2. Mounts all service routers (auth, installation, telemetry, chat, forecast)
  3. Exposes MCP server at /mcp/*
  4. Serves /api/config/agent-url for frontend compatibility
  5. Replicates ALL page routes from the Flask server.py

Runs on port 5000 — drop-in replacement for the Flask monolith.
The existing frontend HTML pages require zero changes.
"""
import logging, os, sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# ── ensure project root is importable ────────────────────────────────────────
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../"))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from v2.shared.db import get_pool, close_pool
from v2.gateway.seed import seed_admin_if_needed
from v2.services.auth.router        import router as auth_router
from v2.services.installation.router import router as install_router
from v2.services.telemetry.router    import router as telemetry_router
from v2.services.forecast.router     import router as forecast_router
from v2.mcp.server                   import router as mcp_router

# ── logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("gateway")

SITE_DIR = os.path.abspath(os.path.join(ROOT, "site"))


# ── lifespan ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("LambdaCast v2 starting up …")
    pool = await get_pool()
    log.info("Database pool ready")
    await seed_admin_if_needed(pool)
    yield
    await close_pool()
    log.info("LambdaCast v2 shut down")


# ── app ───────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="LambdaCast v2",
    version="2.0.0",
    description="Solar energy monitoring & forecasting platform",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)

# ── include all routers ───────────────────────────────────────────────────────
for r in (auth_router, install_router, telemetry_router,
          forecast_router, mcp_router):
    app.include_router(r)


# ── misc API shims ────────────────────────────────────────────────────────────

@app.get("/api/config/agent-url")
async def agent_url():
    url = os.environ.get("AGENT_API_URL", "").rstrip("/")
    return JSONResponse({"agent_url": url})


@app.get("/name")
async def get_name():
    return os.environ.get("SUNALYZER_NAME", "LambdaCast")


@app.get("/health")
async def health():
    try:
        pool = await get_pool()
        await pool.fetchval("SELECT 1")
        return {"status": "ok", "version": "2.0.0", "database": "connected"}
    except Exception as e:
        return JSONResponse(status_code=503, content={"status": "error", "detail": str(e)})


# ── page routes (mirror Flask server.py exactly) ──────────────────────────────

def _page(filename: str) -> FileResponse:
    path = os.path.join(SITE_DIR, filename)
    if not os.path.isfile(path):
        from fastapi import HTTPException
        raise HTTPException(404, f"Page not found: {filename}")
    return FileResponse(path)


@app.get("/")
async def index():
    return RedirectResponse("/login", status_code=302)


@app.get("/login")
async def login_page():
    return _page("login.html")


@app.get("/platform")
async def platform_page():
    return _page("platform.html")


@app.get("/platform/installations")
async def installations_page():
    return _page("installations.html")


@app.get("/platform/installations/new")
async def installation_new_page():
    return _page("installation_form.html")


@app.get("/platform/installations/{installation_id}/edit")
async def installation_edit_page(installation_id: int):
    return _page("installation_form.html")


@app.get("/platform/installations/{installation_id}")
async def installation_detail_redirect(installation_id: int):
    return RedirectResponse(f"/platform/installations/{installation_id}/monitor", status_code=302)


@app.get("/platform/installations/{installation_id}/monitor")
async def installation_monitor_page(installation_id: int):
    return _page("installation_monitor.html")


@app.get("/platform/map")
async def platform_map_page():
    return _page("map.html")


@app.get("/admin")
async def admin_page():
    return _page("admin.html")


@app.get("/admin/installations")
async def admin_installations_page():
    return _page("admin_installations.html")


@app.get("/admin/users")
async def admin_users_page():
    return _page("admin_users.html")


@app.get("/admin/map")
async def admin_map_page():
    return _page("admin_map.html")


@app.get("/admin/models")
async def admin_models_page():
    return _page("admin_models.html")


# ── static files (css, js, img, favicon) ─────────────────────────────────────
# Must be mounted AFTER all explicit routes so they don't shadow API paths.
if os.path.isdir(SITE_DIR):
    app.mount("/", StaticFiles(directory=SITE_DIR, html=False), name="site")
