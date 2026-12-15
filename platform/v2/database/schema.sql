-- ============================================================
-- LambdaCast v2 — PostgreSQL Schema
-- Single database, 4 schemas matching service boundaries
-- ============================================================

-- ─── Auth Schema ────────────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS auth;

CREATE TABLE IF NOT EXISTS auth.organizations (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    address     TEXT,
    country     TEXT NOT NULL DEFAULT 'Tunisia',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS auth.users (
    id              SERIAL PRIMARY KEY,
    username        TEXT NOT NULL UNIQUE,
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'USER' CHECK (role IN ('ADMIN', 'USER')),
    organization_id INTEGER REFERENCES auth.organizations(id) ON DELETE SET NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_users_username ON auth.users(username);
CREATE INDEX IF NOT EXISTS idx_users_email    ON auth.users(email);

-- ─── Installations Schema ────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS installations;

CREATE TABLE IF NOT EXISTS installations.installations (
    id                      SERIAL PRIMARY KEY,
    name                    TEXT NOT NULL,
    owner_user_id           INTEGER NOT NULL,   -- soft ref to auth.users
    organization_id         INTEGER,            -- soft ref to auth.organizations

    -- Location
    latitude                DOUBLE PRECISION CHECK (latitude  BETWEEN -90  AND  90),
    longitude               DOUBLE PRECISION CHECK (longitude BETWEEN -180 AND 180),
    address                 TEXT,
    city                    TEXT,
    governorate             TEXT,
    delegation              TEXT,
    region                  TEXT,
    country                 TEXT NOT NULL DEFAULT 'Tunisia',

    -- PV system
    installed_capacity_kwp  NUMERIC(10,3),
    panel_manufacturer      TEXT,
    panel_model             TEXT,
    panel_technology        TEXT CHECK (panel_technology IN
                                ('monocrystalline','polycrystalline','thin_film','bifacial')),
    panel_power_wp          NUMERIC(8,2),
    number_of_panels        INTEGER CHECK (number_of_panels > 0),
    tilt                    NUMERIC(5,2) CHECK (tilt    BETWEEN 0 AND  90),
    azimuth                 NUMERIC(6,2) CHECK (azimuth BETWEEN 0 AND 360),

    -- Inverter
    inverter_manufacturer   TEXT,
    inverter_model          TEXT,
    inverter_capacity_kw    NUMERIC(8,3),

    -- Admin
    installation_date       DATE,
    status                  TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','inactive','maintenance')),
    notes                   TEXT,

    -- Device integration (grabber plugin)
    device_type             TEXT,   -- iSolarCloud | Fronius | Sunsynk | Dummy
    device_params           JSONB,  -- plugin-specific params

    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_installations_owner  ON installations.installations(owner_user_id);
CREATE INDEX IF NOT EXISTS idx_installations_status ON installations.installations(status);

-- PVGIS cache
CREATE TABLE IF NOT EXISTS installations.pvgis_cache (
    installation_id         INTEGER PRIMARY KEY,  -- soft ref to installations.installations
    annual_production_kwh   NUMERIC(10,2),
    specific_yield_kwh_kwp  NUMERIC(10,2),
    performance_ratio       NUMERIC(5,4),
    irradiation_kwh_m2_year NUMERIC(10,2),
    monthly_production_json JSONB,   -- array [Jan..Dec] kWh
    pvgis_params_json       JSONB,
    pvgis_database          TEXT DEFAULT 'PVGIS-SARAH2',
    pvgis_api_version       TEXT DEFAULT 'v5_2',
    raw_response_json       JSONB,
    calculated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ─── Telemetry Schema ────────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS telemetry;

-- Per-installation rolling telemetry (replaces db_<id>.sqlite)
CREATE TABLE IF NOT EXISTS telemetry.readings (
    id              BIGSERIAL PRIMARY KEY,
    installation_id INTEGER NOT NULL,   -- soft ref to installations.installations
    ts              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Power (all in kW to match original schema)
    produced        NUMERIC(12,4) NOT NULL DEFAULT 0,
    consumed_grid   NUMERIC(12,4) NOT NULL DEFAULT 0,
    consumed_pv     NUMERIC(12,4) NOT NULL DEFAULT 0,
    consumed_total  NUMERIC(12,4) NOT NULL DEFAULT 0,
    fed_in          NUMERIC(12,4) NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_readings_install_ts
    ON telemetry.readings(installation_id, ts DESC);

-- Aggregation tables (replicate days/months/years/all_time)
CREATE TABLE IF NOT EXISTS telemetry.aggregates (
    installation_id INTEGER NOT NULL,
    period_type     TEXT NOT NULL CHECK (period_type IN ('day','month','year','all_time')),
    period_key      TEXT NOT NULL,   -- '2026-10-07' / '2026-10' / '2026' / 'all_time'
    produced_a      NUMERIC(16,4) NOT NULL DEFAULT 0,
    produced_b      NUMERIC(16,4) NOT NULL DEFAULT 0,
    consumed_a      NUMERIC(16,4) NOT NULL DEFAULT 0,
    consumed_b      NUMERIC(16,4) NOT NULL DEFAULT 0,
    fed_in_a        NUMERIC(16,4) NOT NULL DEFAULT 0,
    fed_in_b        NUMERIC(16,4) NOT NULL DEFAULT 0,
    PRIMARY KEY (installation_id, period_type, period_key)
);

CREATE INDEX IF NOT EXISTS idx_aggregates_install
    ON telemetry.aggregates(installation_id);

-- High-scores
CREATE TABLE IF NOT EXISTS telemetry.highscores (
    installation_id INTEGER NOT NULL,
    type            TEXT NOT NULL DEFAULT 'production',
    value           NUMERIC(12,4) NOT NULL DEFAULT 0,
    recorded_on     DATE,
    PRIMARY KEY (installation_id, type)
);

-- ─── MCP Schema ─────────────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS mcp;

-- Tool call audit log (optional, useful for debugging)
CREATE TABLE IF NOT EXISTS mcp.tool_calls (
    id          BIGSERIAL PRIMARY KEY,
    tool_name   TEXT NOT NULL,
    arguments   JSONB,
    result      JSONB,
    caller      TEXT,           -- IP or service name
    duration_ms INTEGER,
    called_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ─── Read-only user for external agents ─────────────────────
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lambdacast_ro') THEN
        CREATE USER lambdacast_ro WITH PASSWORD 'CHANGE_IN_PROD';
    END IF;
END $$;

GRANT CONNECT ON DATABASE lambdacast TO lambdacast_ro;
GRANT USAGE ON SCHEMA telemetry TO lambdacast_ro;
GRANT SELECT ON telemetry.readings    TO lambdacast_ro;
GRANT SELECT ON telemetry.aggregates  TO lambdacast_ro;
GRANT SELECT ON telemetry.highscores  TO lambdacast_ro;
GRANT USAGE ON SCHEMA installations TO lambdacast_ro;
GRANT SELECT ON installations.installations TO lambdacast_ro;
