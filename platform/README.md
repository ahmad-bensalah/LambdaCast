# LambdaCast Platform (v2)

> Part of the [LambdaCast monorepo](../README.md). Model files come from [`research/timeseries-fss`](../research/timeseries-fss) — see [`models/README.md`](models/README.md).

**Solar energy monitoring, forecasting, and AI platform** — Tunisia

Monitors real PV installations via device APIs (iSolarCloud, Fronius, Sunsynk), stores time-series telemetry in PostgreSQL, generates ML-based forecasts (ARX, SARIMAX), and exposes everything through a REST API, an interactive web dashboard, and an **MCP server** for AI agent integration.

---

## Table of Contents

1. [Quick Start](#quick-start)
2. [Architecture](#architecture)
3. [Running Services](#running-services)
4. [Where the Data Lives](#where-the-data-lives)
5. [Database Tables Reference](#database-tables-reference)
6. [REST API Reference](#rest-api-reference)
7. [MCP Server (AI Agent)](#mcp-server-ai-agent)
8. [ML Forecasting](#ml-forecasting)
9. [Device Management](#device-management)
10. [iSolarCloud OAuth](#isolarcloud-oauth)
11. [Testing & Verification](#testing--verification)
12. [Project Structure](#project-structure)
13. [Credentials](#credentials)

---

## Quick Start

```bash
cd platform

# Start the full stack
docker compose -f docker-compose-v2.yml up -d

# Check everything is healthy
docker compose -f docker-compose-v2.yml ps
curl http://localhost:5000/health
```

**Open the dashboard**: http://localhost:5000  
**Login**: the admin user from `SUNALYZER_ADMIN_USER` / `SUNALYZER_ADMIN_PASSWORD` in `.env`

---

## Architecture

```
                    ┌─────────────────────────────────────┐
                    │   Browser / AI Agent / MCP Client   │
                    └────────────────┬────────────────────┘
                                     │ HTTP :5000
                    ┌────────────────▼────────────────────┐
                    │         API Gateway (FastAPI)        │
                    │  v2/gateway/app.py                   │
                    │                                      │
                    │  ┌──────────────────────────────┐   │
                    │  │  Service Routers              │   │
                    │  │  ├─ auth/router.py            │   │
                    │  │  ├─ installation/router.py    │   │
                    │  │  ├─ telemetry/router.py       │   │
                    │  │  ├─ forecast/router.py        │   │
                    │  │  └─ chat/router.py            │   │
                    │  └──────────────────────────────┘   │
                    │  ┌──────────────────────────────┐   │
                    │  │  MCP Server (v2/mcp/server.py)│   │
                    │  │  7 AI tools via HTTP/SSE      │   │
                    │  └──────────────────────────────┘   │
                    │  ┌──────────────────────────────┐   │
                    │  │  Static Site (site/*.html)    │   │
                    │  └──────────────────────────────┘   │
                    └────────────────┬────────────────────┘
                                     │
               ┌─────────────────────┼──────────────────────┐
               │                     │                      │
    ┌──────────▼──────────┐  ┌───────▼───────┐  ┌──────────▼──────────┐
    │  PostgreSQL :5433   │  │  ML Models    │  │  iSolarCloud Bridge  │
    │  4 schemas          │  │  models/*.pkl │  │  :8000 OAuth proxy  │
    │  lambdacast DB      │  │  ARX SARIMAX  │  │  Plant: 1730443     │
    └─────────────────────┘  └───────────────┘  └──────────────────────┘
               ▲
               │ writes every 5s
    ┌──────────┴──────────┐
    │  Grabber Worker     │
    │  v2/grabber/main.py │
    │  polls devices      │
    └─────────────────────┘
```

---

## Running Services

| Container | Port | Role | Image |
|-----------|------|------|-------|
| `lambdacast-v2-gateway` | **5000** | All APIs + frontend + MCP | `lambdacast-v2-gateway` |
| `lambdacast-v2-postgres` | **5433** (host) / 5432 (Docker) | PostgreSQL database | `postgres:16-alpine` |
| `lambdacast-v2-grabber` | — | Polls devices, writes to PostgreSQL every 5s | `lambdacast-v2-grabber` |
| `lambdacast-v2-bridge` | **8000** | iSolarCloud OAuth2 proxy | `lambdacastt-bridge` |

### Management commands

```bash
# Start everything
docker compose -f docker-compose-v2.yml up -d

# Stop everything
docker compose -f docker-compose-v2.yml down

# Check status
docker compose -f docker-compose-v2.yml ps

# Restart a single service
docker compose -f docker-compose-v2.yml restart gateway

# Follow logs
docker logs lambdacast-v2-gateway -f      # API, MCP, errors
docker logs lambdacast-v2-grabber -f      # Device polling activity
docker logs lambdacast-v2-bridge -f       # iSolarCloud OAuth events

# Rebuild after code changes
docker compose -f docker-compose-v2.yml build gateway
docker compose -f docker-compose-v2.yml up -d gateway
```

---

## Where the Data Lives

### 1. PostgreSQL — all production data

Stored in Docker volume **`lambdacast-v2-pg-data`** (persists across restarts).

```
Connection (from host):  postgresql://lambdacast:<password>@localhost:5433/lambdacast
Connection (Docker):     postgresql://lambdacast:<password>@postgres:5432/lambdacast
```

The password is `PG_PASSWORD` from `.env`.

```bash
# Interactive PostgreSQL session
psql "postgresql://lambdacast:<PG_PASSWORD>@localhost:5433/lambdacast"

# Or via Docker
docker exec -it lambdacast-v2-postgres psql -U lambdacast -d lambdacast
```

### 2. ML Models — filesystem

```
models/
  arx_model_unfiltered.pkl      ARX with weather exogenous vars
  armax_model_filtered.pkl      ARMAX filtered variant
  arxfss.pkl                    ARX trained on FSS Sfax data
  sarimax_model_unfiltered.pkl  Seasonal ARIMA with exogenous vars
  ar_model.pkl                  AR only (disabled — too simple)
  disabled_models.json          {"disabled": ["ar_model"]}
```

Mounted into the gateway container at `/app/models` (read-only).

### 3. iSolarCloud OAuth token

```
data/isolarcloud_token.json     persists across bridge restarts
```

### 4. SQLite archives (read-only, not used)

```
data/platform.db       original user/installation data (migrated)
data/db_2.sqlite        original telemetry for installation 2
data/db_4.sqlite        original telemetry for installation 4
data/db_7.sqlite        original telemetry for installation 7
```

---

## Database Tables Reference

### `auth.users`

Platform user accounts.

| Column | Type | Description |
|--------|------|-------------|
| `id` | SERIAL PK | User ID |
| `username` | TEXT UNIQUE | Login name |
| `email` | TEXT UNIQUE | Email address |
| `password_hash` | TEXT | Werkzeug pbkdf2:sha256:260000 |
| `role` | TEXT | `ADMIN` or `USER` |
| `organization_id` | INTEGER | FK → `auth.organizations` |
| `is_active` | BOOLEAN | Account enabled |
| `created_at` | TIMESTAMPTZ | Creation time |
| `last_login` | TIMESTAMPTZ | Last login time |

```sql
-- List all users
SELECT id, username, email, role, is_active, last_login
FROM auth.users ORDER BY id;
```

Current users: `admin` (ADMIN), `lead`, `ali`, `charfi` (all USER)

---

### `installations.installations`

Solar PV site registry.

| Column | Type | Description |
|--------|------|-------------|
| `id` | SERIAL PK | Installation ID |
| `name` | TEXT | Display name |
| `owner_user_id` | INTEGER | FK → `auth.users` |
| `latitude` | DOUBLE | WGS-84 latitude |
| `longitude` | DOUBLE | WGS-84 longitude |
| `installed_capacity_kwp` | NUMERIC | Peak power capacity |
| `panel_technology` | TEXT | mono/poly/thin_film/bifacial |
| `tilt` | NUMERIC | Panel tilt (degrees) |
| `azimuth` | NUMERIC | Panel azimuth (degrees, 180=south) |
| `device_type` | TEXT | `iSolarCloud`, `Fronius`, `Sunsynk`, `Dummy` |
| `device_params` | JSONB | Plugin-specific config (bridge_url, plant_id, etc.) |
| `status` | TEXT | `active`, `inactive`, `maintenance` |

```sql
-- View all installations with device configs
SELECT id, name, installed_capacity_kwp, latitude, longitude,
       device_type, device_params->>'plant_id' AS plant_id, status
FROM installations.installations ORDER BY id;

-- Current installation: id=2, Faculty of Sciences Sfax, 1.0 kWp, iSolarCloud
```

---

### `telemetry.readings`

Time-series power measurements — one row per device poll (every 5 seconds).

| Column | Type | Description |
|--------|------|-------------|
| `id` | BIGSERIAL PK | Row ID |
| `installation_id` | INTEGER | FK → installations |
| `ts` | TIMESTAMPTZ | Timestamp (UTC) |
| `produced` | NUMERIC | Current production (kW) |
| `consumed_grid` | NUMERIC | Grid consumption (kW) |
| `consumed_pv` | NUMERIC | Self-consumption from PV (kW) |
| `consumed_total` | NUMERIC | Total consumption (kW) |
| `fed_in` | NUMERIC | Feed-in to grid (kW) |

```sql
-- Latest 10 readings
SELECT installation_id, ts, produced, consumed_grid, fed_in
FROM telemetry.readings
WHERE installation_id = 2
ORDER BY ts DESC LIMIT 10;

-- Average production per hour today
SELECT DATE_TRUNC('hour', ts) AS hour,
       AVG(produced) AS avg_kw,
       MAX(produced) AS peak_kw
FROM telemetry.readings
WHERE installation_id = 2
  AND ts::date = CURRENT_DATE
GROUP BY 1 ORDER BY 1;

-- Total rows per installation
SELECT installation_id, COUNT(*) AS rows, MIN(ts) AS first, MAX(ts) AS latest
FROM telemetry.readings GROUP BY installation_id;
```

Currently: **~7,200 rows** for installation 2

---

### `telemetry.aggregates`

Period rollups for fast historical queries. Updated by the grabber on each poll.

| Column | Type | Description |
|--------|------|-------------|
| `installation_id` | INTEGER | FK → installations |
| `period_type` | TEXT | `day`, `month`, `year`, `all_time` |
| `period_key` | TEXT | `2026-10-08`, `2026-10`, `2026`, `all_time` |
| `produced_a` | NUMERIC | Cumulative kWh at period **start** |
| `produced_b` | NUMERIC | Cumulative kWh **latest** |
| `consumed_a` | NUMERIC | Consumption at period start |
| `consumed_b` | NUMERIC | Consumption latest |
| `fed_in_a` | NUMERIC | Feed-in at period start |
| `fed_in_b` | NUMERIC | Feed-in latest |

**Period production** = `produced_b - produced_a`

```sql
-- Daily production for the last 30 days
SELECT period_key AS date,
       ROUND((produced_b - produced_a)::numeric, 3) AS kwh_produced,
       ROUND((fed_in_b - fed_in_a)::numeric, 3) AS kwh_fed_in
FROM telemetry.aggregates
WHERE installation_id = 2 AND period_type = 'day'
ORDER BY period_key DESC LIMIT 30;

-- Monthly totals
SELECT period_key AS month,
       ROUND((produced_b - produced_a)::numeric, 2) AS kwh
FROM telemetry.aggregates
WHERE installation_id = 2 AND period_type = 'month'
ORDER BY period_key DESC;

-- All-time total
SELECT ROUND((produced_b - produced_a)::numeric, 2) AS total_kwh
FROM telemetry.aggregates
WHERE installation_id = 2 AND period_type = 'all_time';
```

---

### `telemetry.highscores`

Peak production records.

```sql
SELECT installation_id, type, value AS peak_kw, recorded_on
FROM telemetry.highscores ORDER BY installation_id;
```

---

## REST API Reference

**Base URL**: `http://localhost:5000`  
**Interactive Docs**: http://localhost:5000/api/docs  
**ReDoc**: http://localhost:5000/api/redoc

### Authentication

All `/api/*` routes require a Bearer token (except `/api/auth/login` and `/api/auth/register`).

```bash
# Step 1: Login to get a token
TOKEN=$(curl -s -X POST http://localhost:5000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# Step 2: Use token in requests
curl http://localhost:5000/api/auth/me \
  -H "Authorization: Bearer $TOKEN"
```

The token is also set as an HttpOnly cookie `access_token` — so browser pages work without JavaScript token management.

### Auth Endpoints

```bash
# Login
curl -s -X POST http://localhost:5000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}'

# Get current user
curl -s http://localhost:5000/api/auth/me \
  -H "Authorization: Bearer $TOKEN"

# Validate a token (internal use / AI agents)
curl -s -X POST http://localhost:5000/api/auth/validate \
  -H "Content-Type: application/json" \
  -d "{\"token\":\"$TOKEN\"}"
```

### Installations

```bash
# List all installations
curl -s http://localhost:5000/api/installations \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# Get a specific installation
curl -s http://localhost:5000/api/installations/2 \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# GeoJSON map data
curl -s http://localhost:5000/api/installations/map \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# Device configuration
curl -s http://localhost:5000/api/installations/2/device \
  -H "Authorization: Bearer $TOKEN"

# Set device config (example: change plant_id)
curl -s -X POST http://localhost:5000/api/installations/2/device \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"device_type":"iSolarCloud","device_params":{"bridge_url":"http://isolarcloud-bridge:8000","plant_id":"1730443"}}'
```

### Telemetry (legacy `/query` — used by dashboard)

These endpoints are fully compatible with the original frontend JavaScript.

```bash
# Current live data (produced, consumed, fed-in, today totals)
curl "http://localhost:5000/query?inst_id=2&type=current" | python3 -m json.tool

# Real-time rolling 24h (1440 rows, 1 per minute)
curl "http://localhost:5000/query?inst_id=2&type=real_time&h=24" \
  | python3 -c "import sys,json; rows=json.load(sys.stdin); print(f'{len(rows)} rows, first={rows[0]}')"

# Historical day
curl "http://localhost:5000/query?inst_id=2&type=historical&table=days&date=2026-10-08"

# Days in a month
curl "http://localhost:5000/query?inst_id=2&type=days_in_month&date=2026-10"

# Months in a year
curl "http://localhost:5000/query?inst_id=2&type=months_in_year&date=2026"

# Available date range
curl "http://localhost:5000/query?inst_id=2&type=dates"

# All-time statistics
curl "http://localhost:5000/query?inst_id=2&type=statistics" | python3 -m json.tool
```

### Forecasting

```bash
# List available ML models
curl -s http://localhost:5000/api/installations/forecast/models \
  -H "Authorization: Bearer $TOKEN"

# Generate forecast for today (best available model)
curl -s "http://localhost:5000/api/installations/2/forecast" \
  -H "Authorization: Bearer $TOKEN" | python3 -c "
import sys,json; d=json.load(sys.stdin)
print(f'Model: {d[\"selected_model\"]}')
print(f'Tomorrow: {d[\"tomorrow_kwh\"]} kWh  Peak hour: {d[\"peak_hour_tomorrow\"]}')
print('Hourly (first 6h):', [h[\"predicted_w\"] for h in d[\"hourly\"][:6]])"

# Forecast with specific model and date
curl -s "http://localhost:5000/api/installations/2/forecast?model=arx_model_unfiltered&date=2026-10-09" \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# Get current Air Quality Index (IQAir)
curl -s "http://localhost:5000/api/installations/2/aqi" \
  -H "Authorization: Bearer $TOKEN"
```

### Admin Endpoints (ADMIN role only)

```bash
# Fleet statistics
curl -s http://localhost:5000/api/admin/solar-statistics \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# All installations (admin fleet view)
curl -s http://localhost:5000/api/admin/installations \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# Fleet map (GeoJSON all installations)
curl -s "http://localhost:5000/api/admin/installations/map" \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# List users
curl -s http://localhost:5000/api/admin/users \
  -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# Create a new user
curl -s -X POST http://localhost:5000/api/admin/users \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"username":"newuser","email":"new@example.com","password":"securepass123","role":"USER"}'

# Reset a user password
curl -s -X POST http://localhost:5000/api/admin/users/2/reset-password \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"password":"newpassword123"}'

# Enable / disable a forecast model
curl -s -X PATCH http://localhost:5000/api/admin/forecast/models/ar_model/enable \
  -H "Authorization: Bearer $TOKEN"

curl -s -X PATCH http://localhost:5000/api/admin/forecast/models/ar_model/disable \
  -H "Authorization: Bearer $TOKEN"
```

---

## MCP Server (AI Agent)

The MCP server is built into the gateway — no separate deployment needed.

**Base URL**: `http://localhost:5000/mcp`

### Authentication options

```bash
# Option 1: Service token (no user login — ideal for AI agents)
-H "X-MCP-Token: $MCP_SERVICE_TOKEN"

# Option 2: User JWT (same token as REST API)
-H "Authorization: Bearer $TOKEN"
```

### Endpoints

| Endpoint | Method | Auth | Description |
|----------|--------|------|-------------|
| `/mcp/info` | GET | None | Server info — public |
| `/mcp/tools/list` | GET | Token/JWT | List all 7 available tools |
| `/mcp/tools/call` | POST | Token/JWT | Execute a tool, get JSON result |
| `/mcp/sse` | GET | Token/JWT | SSE streaming (query params: `tool`, `args`) |

### All 7 MCP Tools

#### `list_installations`
List all solar installations accessible to the caller.
```bash
curl -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"list_installations","arguments":{}}' | python3 -c "
import sys,json; d=json.load(sys.stdin)
for i in json.loads(d['content'][0]['text']):
    print(f'  id={i[\"id\"]} {i[\"name\"]} {i[\"installed_capacity_kwp\"]}kWp')"
```

#### `get_installation`
Full details for a specific installation.
```bash
curl -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"get_installation","arguments":{"installation_id":2}}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['content'][0]['text'])"
```

#### `get_current_production`
Latest live power reading.
```bash
curl -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"get_current_production","arguments":{"installation_id":2}}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); r=json.loads(d['content'][0]['text']); print(f'produced={r[\"produced\"]}kW ts={r[\"ts\"]}')"
```

#### `get_realtime_data`
Rolling real-time data (up to 24h).
```bash
curl -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"get_realtime_data","arguments":{"installation_id":2,"hours":1}}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); rows=json.loads(d['content'][0]['text']); print(f'{len(rows)} rows, latest={rows[0][\"ts\"]}')"
```

#### `generate_forecast`
ML-based solar production forecast.
```bash
curl -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"generate_forecast","arguments":{"installation_id":2,"date":"2026-10-09"}}' \
  | python3 -c "
import sys,json; d=json.load(sys.stdin); r=json.loads(d['content'][0]['text'])
print(f'tomorrow={r[\"tomorrow_kwh\"]}kWh peak={r[\"peak_hour_tomorrow\"]}')"
```

#### `get_fleet_statistics`
Fleet-wide KPIs.
```bash
curl -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"get_fleet_statistics","arguments":{}}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['content'][0]['text'])"
```

#### `query_telemetry`
Aggregated telemetry query.
```bash
# Daily totals for current month
curl -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"query_telemetry","arguments":{"installation_id":2,"query_type":"days_in_month","date":"2026-10"}}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); rows=json.loads(d['content'][0]['text']); [print(f'  {r[\"date\"]} {r.get(\"produced_self\",0):.2f}+{r.get(\"produced_feed_in\",0):.2f} kWh') for r in rows]"
```

**query_type options**: `current`, `statistics`, `days_in_month`, `months_in_year`, `years_in_all_time`

### SSE Streaming

```bash
# Stream a tool call result via SSE
curl -N "http://localhost:5000/mcp/sse?tool=get_current_production&args=%7B%22installation_id%22%3A2%7D" \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN"
```

### Connecting Claude Desktop or LangChain

Add to Claude Desktop config (`~/.claude/claude_desktop_config.json`):
```json
{
  "mcpServers": {
    "lambdacast": {
      "command": "curl",
      "args": ["-s", "-X", "POST", "http://<SERVER_IP>:5000/mcp/tools/call",
               "-H", "X-MCP-Token: <MCP_SERVICE_TOKEN>",
               "-H", "Content-Type: application/json"]
    }
  }
}
```

For HTTP MCP clients, point to:
- **Tools list**: `GET http://<SERVER_IP>:5000/mcp/tools/list`
- **Tools call**: `POST http://<SERVER_IP>:5000/mcp/tools/call`

### Direct PostgreSQL for AI agents

The read-only user `lambdacast_ro` can query telemetry directly without the API:

```bash
psql "postgresql://lambdacast_ro:<RO_PASSWORD>@localhost:5433/lambdacast"
```

```sql
-- Real-time production (last hour)
SELECT installation_id, ts, produced AS kw, fed_in AS fed_in_kw
FROM telemetry.readings
WHERE ts > NOW() - INTERVAL '1 hour'
ORDER BY ts DESC;

-- Daily energy this month
SELECT period_key AS date,
       ROUND((produced_b - produced_a)::numeric, 3) AS kwh
FROM telemetry.aggregates
WHERE installation_id = 2
  AND period_type = 'day'
  AND period_key LIKE '2026-10%'
ORDER BY period_key;

-- All-time stats
SELECT ROUND((produced_b - produced_a)::numeric, 2) AS total_kwh_produced,
       ROUND((fed_in_b - fed_in_a)::numeric, 2) AS total_kwh_fed_in
FROM telemetry.aggregates
WHERE installation_id = 2 AND period_type = 'all_time';
```

---

## ML Forecasting

### How it works

1. **Weather fetch** — Open-Meteo API (free, no key): solar radiation, temperature, wind, humidity
2. **AQI fetch** — IQAir API: US AQI index (key: `IQAIR_API_KEY` in `.env`)
3. **Feature vector**: `[Solar_Radiation_Wm2, Outdoor_Temp_C, Wind_Speed_ms, Humidity_pct, AQI_US]`
4. **Model inference**: ARX/SARIMAX predicts hourly production (Watts)
5. **Capacity scaling**: auto-scales model output to match the installation's actual kWp

### Available models

| Model ID | Type | Status | Description |
|----------|------|--------|-------------|
| `arx_model_unfiltered` | ARX | ✅ Enabled | AutoReg + weather exogenous (30 lags) |
| `armax_model_filtered` | ARX | ✅ Enabled | ARMAX filtered for outliers |
| `arxfss` | ARX | ✅ Enabled | Trained specifically on FSS Sfax data |
| `sarimax_model_unfiltered` | SARIMAX | ✅ Enabled | Seasonal ARIMA with weather |
| `ar_model` | AR | ❌ Disabled | AR only, no weather features |

### Forecast output format

```json
{
  "status": "ok",
  "selected_model": "arx_model_unfiltered",
  "date": "2026-10-08",
  "tomorrow_kwh": 5.21,
  "peak_hour_tomorrow": "14:00",
  "hourly": [
    {"time": "00:00", "predicted_w": 0.0, "solar_radiation": 0.0, "temp_c": 22.1},
    {"time": "07:00", "predicted_w": 45.2, "solar_radiation": 120.0, "temp_c": 24.3},
    ...
  ],
  "daily": [
    {"date": "2026-10-08", "total_kwh": 4.8, "peak_w": 660.0},
    {"date": "2026-10-09", "total_kwh": 5.21, "peak_w": 710.0}
  ]
}
```

---

## Device Management

### Supported devices

| Device | Protocol | Config keys |
|--------|----------|-------------|
| **iSolarCloud** | HTTP via OAuth bridge | `bridge_url`, `plant_id` |
| **Fronius** | HTTP (Solar API v1) | `host_name`, `has_meter` |
| **Sunsynk/Deye** | Modbus RTU or Solarman V5 TCP | `connection`, `host_name`, `logger_serial` |
| **Dummy** | Synthetic data | none |

### Configure a device via API

```bash
# Set iSolarCloud
curl -s -X POST http://localhost:5000/api/installations/2/device \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "device_type": "iSolarCloud",
    "device_params": {
      "bridge_url": "http://isolarcloud-bridge:8000",
      "plant_id": "1730443"
    }
  }'

# Set Fronius
curl -s -X POST http://localhost:5000/api/installations/2/device \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"device_type":"Fronius","device_params":{"host_name":"192.168.1.100","has_meter":true}}'

# Remove device (stop polling)
curl -s -X DELETE http://localhost:5000/api/installations/2/device \
  -H "Authorization: Bearer $TOKEN"
```

---

## iSolarCloud OAuth

### Check status

```bash
# Bridge health
curl http://localhost:8000/api/health | python3 -m json.tool
# Look for: "authenticated": true, "plant_count": 1

# List plants
curl http://localhost:8000/api/plants | python3 -m json.tool

# Get realtime data from bridge
curl http://localhost:8000/api/realtime | python3 -m json.tool
```

### Re-authorize when token expires

```bash
# Step 1: Get the OAuth URL
curl http://localhost:8000/api/auth-url | python3 -c \
  "import sys,json; print(json.load(sys.stdin)['auth_url'])"
```

Copy the URL and open it in a browser on a machine that can reach `<SERVER_IP>:8000`.

```
https://web3.isolarcloud.com.hk/#/authorized-app?cloudId=2&applicationId=3914&redirectUrl=http://<SERVER_IP>:8000/callback
```

1. Log in to your iSolarCloud account
2. Select plant **1730443 (faculté de sciences sfax)**
3. Click **Authorize**
4. Browser redirects to `http://<SERVER_IP>:8000/callback?code=...`
5. Token saved to `data/isolarcloud_token.json` automatically

### App credentials

| Key | Value |
|-----|-------|
| App ID | `3914` |
| App Key | set in `.env.isolarcloud` (never commit it) |
| Plant ID | `1730443` |

---

## Testing & Verification

### Full test suite (28 checks)

```bash
TOKEN=$(curl -s -X POST http://localhost:5000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
echo $TOKEN > /tmp/lc_token
python3 /tmp/test_v2.py
```

Expected output: `PASSED: 28   FAILED: 0   TOTAL: 28`

### Manual health checks

```bash
# Gateway
curl http://localhost:5000/health
# → {"status":"ok","version":"2.0.0","database":"connected"}

# MCP info (public)
curl http://localhost:5000/mcp/info
# → {"name":"LambdaCast","tools":7,...}

# iSolarCloud bridge
curl http://localhost:8000/api/health
# → {"status":"ok","authenticated":true,"plant_count":1,...}

# PostgreSQL
docker exec lambdacast-v2-postgres pg_isready -U lambdacast
# → /var/run/postgresql:5432 - accepting connections

# Grabber activity (should show rows < 30 seconds old)
docker exec lambdacast-v2-postgres psql -U lambdacast -d lambdacast -c \
  "SELECT installation_id, COUNT(*), MAX(ts) FROM telemetry.readings WHERE ts > NOW()-INTERVAL '30s' GROUP BY 1;"
```

### Test all major features at once

```bash
TOKEN=$(curl -s -X POST http://localhost:5000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<ADMIN_PASSWORD>"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")

# Auth
curl -s http://localhost:5000/api/auth/me -H "Authorization: Bearer $TOKEN" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print('Auth:', d['username'], d['role'])"

# Live telemetry
curl -s "http://localhost:5000/query?inst_id=2&type=current" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print('Live:', d.get('currently_produced_w',0),'W')"

# Forecast
curl -s "http://localhost:5000/api/installations/2/forecast?model=arx_model_unfiltered" \
  -H "Authorization: Bearer $TOKEN" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print('Forecast tomorrow:', d.get('tomorrow_kwh'),'kWh')"

# AQI
curl -s "http://localhost:5000/api/installations/2/aqi" \
  -H "Authorization: Bearer $TOKEN" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print('AQI:', d['aqi_us'], '('+d['source']+')')"

# MCP
curl -s -X POST http://localhost:5000/mcp/tools/call \
  -H "X-MCP-Token: $MCP_SERVICE_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"get_current_production","arguments":{"installation_id":2}}' \
  | python3 -c "import sys,json; d=json.load(sys.stdin); r=json.loads(d['content'][0]['text']); print('MCP produced:', r['produced'],'kW')"
```

---

## Project Structure

```
LambdaCast/
│
├── v2/                               ← New architecture (entry point)
│   ├── gateway/
│   │   ├── app.py                    Main FastAPI app — mounts all routers + static site
│   │   └── seed.py                   Seeds default admin on first start
│   ├── services/
│   │   ├── auth/router.py            JWT auth, login, users, orgs
│   │   ├── installation/router.py   Installation CRUD, map, device config
│   │   ├── telemetry/router.py      /query endpoint (legacy compat) + internal ingest
│   │   ├── forecast/router.py       ML forecast, AQI, model management
│   │   └── chat/router.py           Ollama LLM chat endpoint
│   ├── mcp/
│   │   └── server.py                MCP server — 7 tools, HTTP + SSE transport
│   ├── grabber/
│   │   └── main.py                  Async device poller → writes to PostgreSQL
│   ├── shared/
│   │   └── db.py                    Shared asyncpg connection pool
│   ├── database/
│   │   ├── schema.sql               PostgreSQL DDL (4 schemas)
│   │   └── migrate.py               SQLite → PostgreSQL migration script
│   ├── Dockerfile                   Gateway container
│   ├── Dockerfile.grabber           Grabber container
│   ├── requirements.txt             Gateway Python deps
│   └── requirements.grabber.txt    Grabber Python deps
│
├── backend/                         ← Device plugins & ML engine (reused by v2)
│   ├── devices/
│   │   ├── Dummy.py                 Synthetic data generator
│   │   ├── Fronius.py               Fronius Solar API v1
│   │   ├── Sunsynk.py               Modbus RTU / Solarman V5 TCP
│   │   └── iSolarCloud.py          OAuth2 bridge client
│   ├── forecast_service.py          ML inference engine (ARX, SARIMAX, XGBoost)
│   ├── iqair_service.py             IQAir AQI API client
│   └── forecast_interface.py        Forecast input builder
│
├── site/                            ← Frontend HTML (served by gateway)
│   ├── login.html                   Login page
│   ├── platform.html                User dashboard
│   ├── admin.html                   Admin fleet dashboard
│   ├── installations.html           Installation list
│   ├── installation_monitor.html   Live installation monitor
│   ├── installation_form.html       Create/edit form
│   ├── admin_users.html             User management
│   ├── admin_models.html            ML model management
│   ├── admin_map.html               Fleet map
│   ├── map.html                     User map
│   ├── js/platform_api.js           Shared JS API client
│   └── css/platform.css             Styles
│
├── models/                          ← ML model files
│   ├── arx_model_unfiltered.pkl
│   ├── armax_model_filtered.pkl
│   ├── arxfss.pkl
│   ├── sarimax_model_unfiltered.pkl
│   └── disabled_models.json
│
├── data/                            ← Runtime data
│   ├── config.yml                   Device/grabber config (legacy, still read)
│   ├── isolarcloud_token.json       OAuth token (persisted)
│   ├── platform.db                  Original SQLite (archived)
│   └── db_*.sqlite                  Original telemetry (archived)
│
├── local_testing/
│   └── backend.py                   iSolarCloud OAuth bridge (runs in container)
│
├── docker-compose-v2.yml            ← Production stack definition
├── dockerfile.bridge                ← iSolarCloud bridge image
├── .env                             ← All secrets (git-ignored)
├── SECRETS.md                       ← Credentials reference (git-ignored)
└── README.md                        ← This file
```

---

## Credentials

Full credentials are in **`SECRETS.md`** (git-ignored, never committed).

| Service | URL | Credential |
|---------|-----|-----------|
| LambdaCast UI | http://localhost:5000 | admin / <ADMIN_PASSWORD> |
| API Docs | http://localhost:5000/api/docs | (no auth) |
| PostgreSQL | localhost:5433 | see SECRETS.md |
| MCP API | http://localhost:5000/mcp | X-MCP-Token header |
| iSolarCloud Bridge | http://localhost:8000 | OAuth (auto) |
| IQAir API | — | key in .env |

> ⚠️ **Security note**: Set strong values for `SUNALYZER_ADMIN_PASSWORD`, `PG_PASSWORD`, `MCP_SERVICE_TOKEN` and `INTERNAL_TOKEN` before deploying to any network beyond your local machine. All secrets are in `.env` — that file is git-ignored and must never be committed.
