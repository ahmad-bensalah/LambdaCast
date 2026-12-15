#!/usr/bin/env python3
"""
LambdaCast v2 — SQLite → PostgreSQL Migration
==============================================
Migrates:
  data/platform.db          → auth.* + installations.*
  data/db_<id>.sqlite        → telemetry.*

Usage:
    python v2/database/migrate.py [--dry-run]

Environment:
    DATABASE_URL  postgresql://user:pass@host:5432/lambdacast
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime

# ── psycopg2 is optional; fall back to a clear error message ──
try:
    import psycopg2
    import psycopg2.extras
except ImportError:
    sys.exit("Install psycopg2-binary first:  pip install psycopg2-binary")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://lambdacast:changeme@localhost:5432/lambdacast")
PLATFORM_DB  = os.path.join(os.path.dirname(__file__), "../../data/platform.db")
DATA_DIR     = os.path.join(os.path.dirname(__file__), "../../data")


# ─── helpers ────────────────────────────────────────────────────────────────

def sqlite_conn(path: str) -> sqlite3.Connection:
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def pg_conn():
    return psycopg2.connect(DATABASE_URL)


def log(msg: str, *a):
    print(f"[migrate] {msg}", *a)


# ─── platform.db migration ─────────────────────────────────────────────────

def migrate_platform(dry: bool):
    log("Connecting to platform.db …")
    src = sqlite_conn(PLATFORM_DB)
    dst = pg_conn()

    with src, dst:
        cur_s = src.cursor()
        cur_d = dst.cursor()

        # organizations
        orgs = cur_s.execute("SELECT * FROM organizations").fetchall()
        log(f"  organizations: {len(orgs)} rows")
        if not dry:
            for o in orgs:
                cur_d.execute("""
                    INSERT INTO auth.organizations (id, name, address, country, created_at)
                    VALUES (%s,%s,%s,%s,%s)
                    ON CONFLICT (id) DO NOTHING
                """, (o["id"], o["name"], o["address"],
                      o["country"] or "Tunisia",
                      o["created_at"] or datetime.utcnow().isoformat()))
            # Reset sequence
            cur_d.execute(
                "SELECT setval('auth.organizations_id_seq', COALESCE(MAX(id),1)) FROM auth.organizations")

        # users
        users = cur_s.execute("SELECT * FROM users").fetchall()
        log(f"  users: {len(users)} rows")
        if not dry:
            for u in users:
                cur_d.execute("""
                    INSERT INTO auth.users
                        (id, username, email, password_hash, role, organization_id, is_active, created_at, last_login)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (id) DO NOTHING
                """, (u["id"], u["username"], u["email"], u["password_hash"],
                      u["role"] or "USER", u["organization_id"],
                      bool(u["is_active"]),
                      u["created_at"] or datetime.utcnow().isoformat(),
                      u["last_login"]))
            cur_d.execute(
                "SELECT setval('auth.users_id_seq', COALESCE(MAX(id),1)) FROM auth.users")

        # installations
        insts = cur_s.execute("SELECT * FROM installations").fetchall()
        log(f"  installations: {len(insts)} rows")
        if not dry:
            for i in insts:
                device_params = None
                if i["device_params"]:
                    try:
                        device_params = json.loads(i["device_params"])
                    except Exception:
                        device_params = None

                cur_d.execute("""
                    INSERT INTO installations.installations
                        (id, name, owner_user_id, organization_id,
                         latitude, longitude, address, city, governorate,
                         delegation, region, country, installed_capacity_kwp,
                         panel_manufacturer, panel_model, panel_technology,
                         panel_power_wp, number_of_panels, tilt, azimuth,
                         inverter_manufacturer, inverter_model, inverter_capacity_kw,
                         installation_date, status, notes,
                         device_type, device_params, created_at, updated_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (id) DO NOTHING
                """, (
                    i["id"], i["name"], i["owner_user_id"], i["organization_id"],
                    i["latitude"], i["longitude"], i["address"], i["city"],
                    i["governorate"], i["delegation"], i["region"],
                    i["country"] or "Tunisia",
                    i["installed_capacity_kwp"],
                    i["panel_manufacturer"], i["panel_model"], i["panel_technology"],
                    i["panel_power_wp"], i["number_of_panels"],
                    i["tilt"], i["azimuth"],
                    i["inverter_manufacturer"], i["inverter_model"], i["inverter_capacity_kw"],
                    i["installation_date"], i["status"] or "active",
                    i["notes"], i["device_type"],
                    json.dumps(device_params) if device_params else None,
                    i["created_at"] or datetime.utcnow().isoformat(),
                    i["updated_at"] or datetime.utcnow().isoformat()
                ))
            cur_d.execute(
                "SELECT setval('installations.installations_id_seq', COALESCE(MAX(id),1)) FROM installations.installations")

        if not dry:
            dst.commit()


# ─── per-installation telemetry migration ──────────────────────────────────

def migrate_telemetry(installation_id: int, db_path: str, dry: bool):
    log(f"  installation {installation_id} → {db_path}")
    src = sqlite_conn(db_path)
    dst = pg_conn()

    with src, dst:
        cur_s = src.cursor()
        cur_d = dst.cursor()

        # ── aggregates ────────────────────────────────────────────────────
        mapping = {"days": "day", "months": "month", "years": "year", "all_time": "all_time"}
        for table, period_type in mapping.items():
            try:
                rows = cur_s.execute(f"SELECT * FROM {table}").fetchall()
            except Exception:
                continue   # table doesn't exist in this DB — skip silently
            log(f"    {table}: {len(rows)} rows")
            if not dry:
                for r in rows:
                    cur_d.execute("""
                        INSERT INTO telemetry.aggregates
                            (installation_id, period_type, period_key,
                             produced_a, produced_b, consumed_a, consumed_b,
                             fed_in_a, fed_in_b)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (installation_id, period_type, period_key) DO NOTHING
                    """, (installation_id, period_type, r[0],
                          r[1], r[2], r[3], r[4], r[5], r[6]))

        # ── current reading → one real_time row ──────────────────────────
        try:
            cur_rows = cur_s.execute("SELECT * FROM current WHERE date='cur'").fetchall()
            if cur_rows and not dry:
                c = cur_rows[0]
                cur_d.execute("""
                    INSERT INTO telemetry.readings
                        (installation_id, ts, produced, consumed_grid, consumed_pv, consumed_total, fed_in)
                    VALUES (%s, NOW(), %s, %s, %s, %s, %s)
                """, (installation_id, c[1], c[2], c[3], c[4], c[5]))
        except Exception as e:
            log(f"    current: skip ({e})")

        # ── real_time (last 1440 rows) ────────────────────────────────────
        try:
            rt_rows = cur_s.execute(
                "SELECT time, produced, consumed, fed_in FROM real_time "
                "WHERE time != '...' ORDER BY ID DESC LIMIT 1440"
            ).fetchall()
            log(f"    real_time: {len(rt_rows)} rows")
            if not dry and rt_rows:
                today = datetime.utcnow().strftime("%Y-%m-%d")
                batch = []
                for rt in rt_rows:
                    time_str = rt[0]
                    try:
                        ts = datetime.strptime(f"{today} {time_str}", "%Y-%m-%d %H:%M")
                    except ValueError:
                        continue
                    batch.append((installation_id, ts, rt[1], 0, 0, 0, rt[3]))
                if batch:
                    psycopg2.extras.execute_values(cur_d, """
                        INSERT INTO telemetry.readings
                            (installation_id, ts, produced, consumed_grid, consumed_pv, consumed_total, fed_in)
                        VALUES %s
                        ON CONFLICT DO NOTHING
                    """, batch)
        except Exception as e:
            log(f"    real_time: skip ({e})")

        # ── highscores ────────────────────────────────────────────────────
        try:
            hs_rows = cur_s.execute("SELECT type, value, date FROM highscores").fetchall()
            if hs_rows and not dry:
                for hs in hs_rows:
                    cur_d.execute("""
                        INSERT INTO telemetry.highscores (installation_id, type, value, recorded_on)
                        VALUES (%s, %s, %s, %s)
                        ON CONFLICT (installation_id, type) DO UPDATE
                            SET value = EXCLUDED.value, recorded_on = EXCLUDED.recorded_on
                    """, (installation_id, hs[0], hs[1], hs[2] if hs[2] and hs[2] != '...' else None))
        except Exception as e:
            log(f"    highscores: skip ({e})")

        if not dry:
            dst.commit()


# ─── main ───────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    dry = args.dry_run
    mode = "DRY RUN" if dry else "LIVE"

    print(f"\n{'='*60}")
    print(f"  LambdaCast SQLite → PostgreSQL Migration  [{mode}]")
    print(f"  Target: {DATABASE_URL.split('@')[-1]}")
    print(f"{'='*60}\n")

    # 1. Platform DB
    log("Migrating platform.db …")
    migrate_platform(dry)

    # 2. Per-installation telemetry
    log("Migrating telemetry databases …")
    import glob
    for path in sorted(glob.glob(os.path.join(DATA_DIR, "db_*.sqlite"))):
        basename = os.path.basename(path)         # db_2.sqlite
        inst_id_str = basename[3:-7]              # '2'
        try:
            inst_id = int(inst_id_str)
        except ValueError:
            log(f"  Skipping {basename} — can't parse installation id")
            continue
        try:
            migrate_telemetry(inst_id, path, dry)
        except Exception as e:
            log(f"  ERROR on installation {inst_id}: {e}")

    # 3. Summary
    if not dry:
        dst = pg_conn()
        with dst:
            c = dst.cursor()
            c.execute("SELECT COUNT(*) FROM auth.users")
            n_users = c.fetchone()[0]
            c.execute("SELECT COUNT(*) FROM installations.installations")
            n_inst = c.fetchone()[0]
            c.execute("SELECT COUNT(*) FROM telemetry.readings")
            n_readings = c.fetchone()[0]
            c.execute("SELECT COUNT(*) FROM telemetry.aggregates")
            n_agg = c.fetchone()[0]

        print(f"\n{'='*60}")
        print(f"  Migration complete")
        print(f"  users:        {n_users}")
        print(f"  installations:{n_inst}")
        print(f"  readings:     {n_readings}")
        print(f"  aggregates:   {n_agg}")
        print(f"{'='*60}\n")
    else:
        print("\n[dry-run] No data written. Re-run without --dry-run to apply.\n")


if __name__ == "__main__":
    main()
