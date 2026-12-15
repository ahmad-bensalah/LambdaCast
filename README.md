<p align="center">
  <img src="assets/logo.png" alt="LambdaCast logo: a blue sun above a solar panel" width="168">
</p>

<h1 align="center">LambdaCast</h1>

<p align="center">
  Solar PV monitoring and forecasting for Tunisia,<br>
  from data collection and model research to a web platform, an MCP server and an AI agent.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white" alt="Python 3.12 and 3.13">
  <img src="https://img.shields.io/badge/FastAPI-gateway-009688?logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL 16">
  <img src="https://img.shields.io/badge/LangGraph-agent-1C3C3C" alt="LangGraph">
  <img src="https://img.shields.io/badge/n8n-data%20collection-EA4B71?logo=n8n&logoColor=white" alt="n8n">
  <img src="https://img.shields.io/badge/MCP-7%20tools-0D9488" alt="MCP server">
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose">
</p>

<p align="center">
  <a href="#architecture">Architecture</a>
  ·
  <a href="#modules">Modules</a>
  ·
  <a href="#forecasting-results">Results</a>
  ·
  <a href="#mcp-server">MCP server</a>
  ·
  <a href="#local-setup">Local setup</a>
</p>

<br>

A PV installation produces power every few seconds, but how much it will
produce tomorrow depends on sun, heat, wind, humidity and dust. LambdaCast
brings the whole chain into one repository: it collects plant readings with
weather and air-quality data, studies them in notebooks, trains AR, ARX, ARMAX,
SARIMAX and XGBoost models, and serves live telemetry and forecasts through a
web dashboard, a REST API, an MCP server for AI clients, and a LangGraph agent
that answers questions in plain language.

The reference site is the rooftop installation of the Faculty of Sciences of
Sfax (FSS), monitored through iSolarCloud.

## Architecture

```mermaid
flowchart LR
    devices["PV devices<br/>iSolarCloud · Fronius · Sunsynk"] --> bridge["iSolarCloud<br/>OAuth bridge"]
    bridge --> grabber["Grabber<br/>polls every 5 s"]
    devices --> grabber
    bridge --> n8n["n8n collector<br/>every 3 min"]
    meteo["Open-Meteo<br/>weather + air quality"] --> n8n
    grabber --> pg[("PostgreSQL<br/>auth · installations · telemetry")]
    n8n --> pgw[("PostgreSQL<br/>solar_weather_data")]
    pgw -. exports .-> research["Research notebooks<br/>AR · ARX · ARMAX · SARIMAX · XGBoost"]
    research --> models[["Trained models<br/>.pkl · .joblib"]]
    models --> gateway
    pg --> gateway["Gateway (FastAPI)<br/>REST API · dashboard · MCP"]
    models --> agent["LambdaCast agent<br/>LangGraph + LiteLLM"]
    pgw --> agent
    gateway -. AGENT_API_URL .-> agent

    classDef src fill:#fde68a,stroke:#d97706,color:#1b1b1b
    classDef db fill:#c7d2fe,stroke:#4f46e5,color:#1b1b1b
    classDef ml fill:#99f6e4,stroke:#0d9488,color:#1b1b1b
    classDef app fill:#dbeafe,stroke:#1d4ed8,color:#1b1b1b
    class devices,meteo src
    class pg,pgw db
    class research,models ml
    class gateway,agent,grabber,bridge,n8n app
```

Two paths feed the data. The **grabber** in the platform polls each
installation's device every 5 seconds and writes power readings and period
rollups to PostgreSQL. The **n8n workflow** in `data-collection/` runs every
3 minutes and stores plant output together with irradiance, temperature, dew
point, wind, humidity, rain, PM2.5 and PM10 in one `solar_weather_data` table.

The **research** notebooks turn exported data into models. The platform's
forecast service loads those models, fetches the next day's weather from
Open-Meteo and the air quality from IQAir, and predicts hourly production,
scaled to each installation's capacity. The **agent** reads the same weather
table, calls the same models as tools, and explains the result.

## Modules

| Path | What it is | Stack | Came from |
|---|---|---|---|
| [`platform/`](platform) | Monitoring and forecasting platform: API gateway, device grabber, iSolarCloud bridge, web dashboard, MCP server | FastAPI, asyncpg, PostgreSQL 16, Docker Compose, Bootstrap, ECharts, Leaflet | `LambdaCast-dev` |
| [`agent/`](agent) | Conversational agent that queries PostgreSQL and runs forecasts | LangGraph, LiteLLM, statsmodels, FastAPI | `Lamba-Cast-Agent` |
| [`data-collection/`](data-collection) | Scheduled workflow merging plant, weather and air-quality data | n8n, Open-Meteo, PostgreSQL | `Data-Collection-Workflow` |
| [`research/timeseries-fss/`](research/timeseries-fss) | Classical time-series models on FSS data, filtered vs. unfiltered | statsmodels, scikit-learn | `TimeSeriesForcasting-fss` |
| [`research/timeseries-plant/`](research/timeseries-plant) | Classical time-series pipeline on a plant inverter export | statsmodels, astral, scikit-learn | `TimeSeriesForcasting` |
| [`research/ml-xgboost-fss/`](research/ml-xgboost-fss) | Machine-learning model for two FSS panels | XGBoost, scikit-learn | `MachineLearningForecasting` |

Every module keeps its own README with the full details, and every Python
module keeps its own `pyproject.toml` and `uv.lock`, so each one installs and
runs on its own.

## Forecasting results

**Classical models, FSS data** (`research/timeseries-fss`, test set, 70/20/10
chronological split):

| Model | Data | Order | Test MSE | Test MAE | Test R² |
|---|---|---|---|---|---|
| AR | unfiltered | AR(50) | 1715.39 | 20.903 | **0.973** |
| ARX | unfiltered | ARX(50) | 2021.78 | 33.218 | 0.968 |
| AR | filtered | AR(50) | 3895.26 | 41.245 | 0.934 |
| ARX | filtered | ARX(46) | 3980.96 | 47.452 | 0.933 |
| ARMAX | unfiltered | (1,0,3) | 4223.14 | 38.169 | 0.933 |

**Shared XGBoost model, two FSS panels** (`research/ml-xgboost-fss`, daylight
hours, most recent ~20% held out):

| Panel | MAE | RMSE | R² |
|---|---|---|---|
| PV1 | 14.4 W | 24.6 W | 0.964 |
| PV2 | 12.2 W | 22.4 W | 0.966 |

Models served by the platform:

| Model ID | Type | Status |
|---|---|---|
| `arx_model_unfiltered` | ARX with weather inputs, 30 lags | enabled |
| `armax_model_filtered` | ARMAX, outlier-filtered | enabled |
| `arxfss` | ARX trained on FSS data | enabled |
| `sarimax_model_unfiltered` | Seasonal ARIMA with weather | enabled |
| `ar_model` | AR only, no weather | disabled |

## Platform services

| Container | Port | Role |
|---|---|---|
| `lambdacast-v2-gateway` | 5000 | REST API, web dashboard, MCP server |
| `lambdacast-v2-postgres` | 5433 on the host | PostgreSQL 16 |
| `lambdacast-v2-grabber` | none | Polls devices and writes telemetry every 5 s |
| `lambdacast-v2-bridge` | 8000 | iSolarCloud OAuth2 proxy |

Supported devices: **iSolarCloud** (through the OAuth bridge), **Fronius**
(Solar API v1), **Sunsynk / Deye** (Modbus RTU or Solarman V5 TCP) and a
**Dummy** device that generates synthetic data.

<table>
  <tr>
    <td width="50%" valign="top">
      <b>Installation monitor</b><br>
      Live production, energy flow and AI forecast for one site.<br><br>
      <img src="platform/doc/image.png" alt="LambdaCast installation monitor for the Faculty of Sciences Sfax">
    </td>
    <td width="50%" valign="top">
      <b>Fleet dashboard</b><br>
      Installations, capacity, national forecast and users.<br><br>
      <img src="platform/doc/image1.png" alt="LambdaCast admin fleet dashboard">
    </td>
  </tr>
</table>

## MCP server

The MCP server is built into the gateway at `http://localhost:5000/mcp`. AI
clients authenticate with the `X-MCP-Token` header (the `MCP_SERVICE_TOKEN`
value) or with a user's JWT.

| Tool | Answers |
|---|---|
| `list_installations` | Which installations the caller can see |
| `get_installation` | Full details of one installation |
| `get_current_production` | The latest live power reading |
| `get_realtime_data` | Recent real-time readings |
| `generate_forecast` | An hourly and daily production forecast |
| `get_fleet_statistics` | Totals across the fleet |
| `query_telemetry` | Current values, statistics, and daily, monthly or yearly energy |

Endpoints: `GET /mcp/info`, `GET /mcp/tools/list`, `POST /mcp/tools/call`,
and `GET /mcp/sse` for streaming. Examples for each tool are in the
[platform README](platform/README.md#mcp-server-ai-agent).

## Local setup

Docker with Compose for the platform; Python 3.13 with
[uv](https://docs.astral.sh/uv/) for the agent and the research notebooks.

**Platform**

```bash
cd platform
cp .env.example .env                 # then set real passwords and tokens
# the bridge also needs .env.isolarcloud with your iSolarCloud app credentials

# copy the trained models in (see platform/models/README.md)
cp ../research/timeseries-fss/models/arx_model_unfiltered.pkl models/
cp ../research/timeseries-fss/models/armax_model_filtered.pkl models/
cp ../research/timeseries-fss/models/ar_model.pkl             models/
cp ../research/timeseries-fss/models/arx_model.pkl            models/arxfss.pkl

docker compose -f docker-compose-v2.yml up -d
```

| Service | URL |
|---|---|
| Dashboard | http://localhost:5000 |
| API docs | http://localhost:5000/api/docs |
| MCP | http://localhost:5000/mcp |
| iSolarCloud bridge | http://localhost:8000 |

**Agent**

```bash
cd agent
cp .env.example .env                 # PostgreSQL DSN and LiteLLM settings
uv sync
uv run langgraph dev                 # LangGraph dev server
# or, for the dashboard:
uv run uvicorn api_server:app --host 0.0.0.0 --port 8001
```

**Data collection**: import `data-collection/data_collector_workflow.json`
into n8n and attach your PostgreSQL credentials.

**Research**

```bash
cd research/timeseries-fss           # or timeseries-plant, ml-xgboost-fss
uv sync                              # where a pyproject.toml is present
```

Add the raw data file named in the module's README, then run the notebooks in
numbered order.

## Configuration

The platform reads its settings from `platform/.env` (template:
[`platform/.env.example`](platform/.env.example)). The ones you are most likely
to change:

| Variable | Purpose |
|---|---|
| `PG_PASSWORD` | PostgreSQL password |
| `SUNALYZER_SECRET_KEY` | JWT signing key |
| `SUNALYZER_ADMIN_USER`, `SUNALYZER_ADMIN_PASSWORD` | First admin account, seeded on start |
| `MCP_SERVICE_TOKEN` | Token for AI clients of the MCP server |
| `INTERNAL_TOKEN` | Token between the grabber and the gateway |
| `IQAIR_API_KEY` | Air-quality input for forecasts |
| `AGENT_API_URL` | Where the dashboard finds the agent |
| `PRICE_PER_KWH`, `REVENUE_PER_FED_IN` | Grid price and feed-in revenue per kWh |

The agent reads `agent/.env` (template:
[`agent/.env.example`](agent/.env.example)): `POSTGRES_DSN`, the `LITELLM_*`
settings and the model paths.

**Never commit `.env`, `.env.isolarcloud` or `SECRETS.md`.** All three are
git-ignored.

## Layout

```text
LambdaCast/
├── assets/                  Logo
├── platform/                Gateway, grabber, bridge, dashboard, MCP server
│   ├── v2/                  FastAPI gateway, service routers, MCP, grabber, schema
│   ├── backend/             Device plugins and the forecast engine
│   ├── site/                Web dashboard (HTML, CSS, JavaScript)
│   ├── models/              Runtime model folder (filled from research/)
│   ├── data/                Runtime data and config.yml
│   └── doc/                 Screenshots and install notes
├── agent/                   LangGraph agent and its HTTP API
├── data-collection/         n8n workflow
└── research/
    ├── timeseries-fss/      AR, ARX, ARMAX, SARIMAX on FSS data
    ├── timeseries-plant/    AR, ARX, ARMAX on a plant inverter export
    └── ml-xgboost-fss/      Shared XGBoost model for two panels
```

## Built with

Python, FastAPI, asyncpg, PostgreSQL 16, Docker Compose, n8n, LangGraph,
LiteLLM, statsmodels, scikit-learn, XGBoost, pandas, Open-Meteo, IQAir,
Bootstrap, ECharts, Chart.js and Leaflet.

## Limits

- Raw datasets are not in the repository. Each research module says which file
  to add before running it.
- `sarimax_model_unfiltered.pkl` is not committed. Run
  `research/timeseries-fss/notebooks/8_SARIMAX_unfiltered.ipynb` to produce it.
- The iSolarCloud bridge image expects `platform/local_testing/backend.py`, and
  the gateway's docstring lists a chat router that is not in `v2/services/`.
  Neither file was in the source repositories.
- The XGBoost model covers January to August only, and every model was trained
  on one site in Sfax. Accuracy on other seasons and sites is not yet measured.
- Forecast models were trained on hourly data. Live 3-minute or 5-second data
  must be resampled to hourly before inference.
- The Compose stack is for local use: it has default passwords and no TLS.

## License

The platform is released under the [MIT license](platform/LICENSE), inherited
from Sunalyzer (copyright 2022 VanKurt), on which it is based. The other modules do not have a license file yet.
