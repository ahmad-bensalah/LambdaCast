# LambdaCast Agent

> Part of the [LambdaCast monorepo](../README.md) · module `agent`. The platform dashboard finds it through `AGENT_API_URL`.

This project contains a LangGraph agent for energy analysis. The planned agent will:

1. Fetch weather and solar-panel data from PostgreSQL.
2. Use a forecasting tool to predict energy production or consumption.
3. Explain results and ask for clarification when a request is incomplete.

## Graph

![LangGraph workflow](graph.png)

## Project layout

```text
agent/
├── agent_app/
│   ├── graph.py              # LangGraph workflow entrypoint (agent_app.graph:graph)
│   ├── state.py              # Shared graph state
│   ├── prompts.py            # System prompt
│   ├── registry.py           # Tools exposed to the LLM
│   ├── db.py                 # PostgreSQL connection helpers
│   ├── database/platform_db.py
│   ├── nodes/
│   │   ├── agent.py          # LLM node (LiteLLM) and tool binding
│   │   └── installations.py
│   └── tools/
│       ├── postgres_tools.py # Read-only queries on solar_weather_data
│       └── forecast_tools.py # AR / ARX / ARMAX / SARIMAX forecasts
├── models.py                 # Model registry and loaders (paths from env)
├── api_server.py             # FastAPI wrapper: GET /health, POST /chat (port 8001)
├── test_agent_langsmith.py   # LangSmith test script
├── langgraph.json            # LangGraph CLI configuration
├── .env.example              # Settings to copy into .env
└── pyproject.toml / uv.lock
```

The forecasting tools load the `.pkl` models saved by
[`research/timeseries-fss`](../research/timeseries-fss/models). Copy them into
`agent/models/` (git-ignored) or point the `*_MODEL_PATH` variables at them.

## Planned tools

### PostgreSQL data tool

The database tool will expose narrow, read-only operations for querying weather and panel measurements. Database credentials will come from environment variables; SQL will use parameterized queries and return validated, serializable records rather than raw database objects.

Expected configuration:

```text
POSTGRES_DSN=postgresql://user:password@host:5432/database
```

### Forecasting tool

The forecasting tool will accept a validated time series, forecast horizon, and model options, then return predictions with timestamps and useful metadata such as the model name and forecast interval. It should remain independent from the database tool so forecasts can also be tested with local or synthetic data.

## Development

Install dependencies and run the LangGraph development server from this directory:

```bash
uv sync
uv run langgraph dev
```

The graph configured for the CLI is `agent_app.graph:graph`.

Or serve it over HTTP for the platform dashboard:

```bash
uv run uvicorn api_server:app --host 0.0.0.0 --port 8001
```

Before connecting production data, copy `.env.example` to `.env`, add the LiteLLM settings and configure PostgreSQL access through `POSTGRES_DSN`.