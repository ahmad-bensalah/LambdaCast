"""
LambdaCast v2 — Device Grabber
================================
Replaces the original grabber.py.
Reads device configs from PostgreSQL, polls devices,
writes telemetry back to PostgreSQL via the internal ingest endpoint.

Supports all original device plugins unchanged (Fronius, Sunsynk, iSolarCloud, Dummy).
"""
import asyncio, importlib, json, logging, os, signal, sys, time
from datetime import datetime

import aiohttp

# ── path setup ────────────────────────────────────────────────────────────────
ROOT        = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../"))
BACKEND_DIR = os.path.join(ROOT, "backend")
for p in (ROOT, BACKEND_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s [grabber] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("grabber")

# ── configuration ─────────────────────────────────────────────────────────────
DATABASE_URL    = os.getenv("DATABASE_URL", "postgresql://lambdacast:changeme@localhost:5432/lambdacast")
GATEWAY_URL     = os.getenv("GATEWAY_URL",  "http://localhost:5000")
INTERNAL_TOKEN  = os.getenv("INTERNAL_TOKEN", "lambdacast-internal")
POLL_INTERVAL_S = int(os.getenv("POLL_INTERVAL_S", "5"))
TIME_ZONE       = os.getenv("TZ", "Africa/Tunis")

_run = True


def _handle_signal(sig, frame):
    global _run
    log.info(f"Signal {sig} received — shutting down")
    _run = False


signal.signal(signal.SIGINT,  _handle_signal)
signal.signal(signal.SIGTERM, _handle_signal)


# ── device loading ────────────────────────────────────────────────────────────

def _load_device(device_type: str, device_params: dict):
    """Load existing device plugin unchanged from backend/devices/."""
    module = importlib.import_module(f"devices.{device_type}")
    cls    = getattr(module, device_type)
    cfg    = type("ConfigMock", (), {"config_data": {"device": device_params}})()
    return cls(cfg)


# ── database helpers ──────────────────────────────────────────────────────────

async def _fetch_installations(pool) -> list[dict]:
    rows = await pool.fetch("""
        SELECT id, name, device_type, device_params
        FROM installations.installations
        WHERE device_type IS NOT NULL AND device_type != ''
    """)
    return [dict(r) for r in rows]


# ── telemetry write ───────────────────────────────────────────────────────────

async def _post_telemetry(session: aiohttp.ClientSession, data: dict):
    url = f"{GATEWAY_URL}/api/telemetry/ingest"
    async with session.post(
        url, json=data,
        headers={"X-Internal-Token": INTERNAL_TOKEN},
        timeout=aiohttp.ClientTimeout(total=10)
    ) as resp:
        if resp.status not in (200, 201):
            text = await resp.text()
            log.error(f"Ingest failed {resp.status}: {text}")


# ── polling ───────────────────────────────────────────────────────────────────

async def _poll_device(installation: dict, session: aiohttp.ClientSession):
    inst_id     = installation["id"]
    device_type = installation["device_type"]
    params_raw  = installation["device_params"]

    if isinstance(params_raw, str):
        try:
            params = json.loads(params_raw)
        except Exception:
            params = {}
    elif isinstance(params_raw, dict):
        params = params_raw
    else:
        params = {}

    params["type"] = device_type

    try:
        device = _load_device(device_type, params)
    except Exception as e:
        log.error(f"Failed to load device plugin '{device_type}' for installation {inst_id}: {e}")
        return

    try:
        # Run blocking device.update() in thread pool to avoid blocking event loop
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, device.update)

        payload = {
            "installation_id":    inst_id,
            "produced":           getattr(device, "current_power_produced_kw",         0.0),
            "consumed_grid":      getattr(device, "current_power_consumed_from_grid_kw",0.0),
            "consumed_pv":        getattr(device, "current_power_consumed_from_pv_kw",  0.0),
            "consumed_total":     getattr(device, "current_power_consumed_total_kw",    0.0),
            "fed_in":             getattr(device, "current_power_fed_in_kw",            0.0),
            "total_produced_kwh": getattr(device, "total_energy_produced_kwh",          0.0),
            "total_consumed_kwh": getattr(device, "total_energy_consumed_kwh",          0.0),
            "total_fed_in_kwh":   getattr(device, "total_energy_fed_in_kwh",            0.0),
            "current_produced_kw":getattr(device, "current_power_produced_kw",          0.0),
        }
        await _post_telemetry(session, payload)
        log.debug(f"Polled installation {inst_id} ({device_type}): "
                  f"{payload['produced']:.3f} kW produced")

    except Exception as e:
        log.error(f"Poll failed for installation {inst_id} ({device_type}): {e}")


# ── main loop ─────────────────────────────────────────────────────────────────

async def main():
    import asyncpg

    log.info(f"LambdaCast v2 Grabber starting (poll every {POLL_INTERVAL_S}s)")

    # Set timezone
    if TIME_ZONE:
        os.environ["TZ"] = TIME_ZONE
        try:
            time.tzset()
            log.info(f"Timezone set to {TIME_ZONE}")
        except AttributeError:
            pass  # Windows

    # Wait for gateway to be available
    log.info("Waiting for gateway …")
    while _run:
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(f"{GATEWAY_URL}/health", timeout=aiohttp.ClientTimeout(total=5)) as r:
                    if r.status == 200:
                        break
        except Exception:
            pass
        await asyncio.sleep(3)

    log.info("Gateway is up. Starting polling loop.")

    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)

    async with aiohttp.ClientSession() as session:
        while _run:
            try:
                installations = await _fetch_installations(pool)
                if not installations:
                    log.warning("No installations with device configs found in database")
                else:
                    tasks = [_poll_device(inst, session) for inst in installations]
                    await asyncio.gather(*tasks, return_exceptions=True)
            except Exception as e:
                log.error(f"Main loop error: {e}")

            # Sleep in small increments so we can react to SIGTERM quickly
            for _ in range(POLL_INTERVAL_S * 10):
                if not _run:
                    break
                await asyncio.sleep(0.1)

    await pool.close()
    log.info("Grabber exited cleanly")


if __name__ == "__main__":
    asyncio.run(main())
