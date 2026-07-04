#!/usr/bin/env python3
"""
PostgreSQL -> MySQL migration tool.

Usage:
    python migrate.py all               # schema + data + FKs/indexes + verify
    python migrate.py schema            # create MySQL tables only
    python migrate.py data              # copy data (resumes automatically)
    python migrate.py constraints       # add indexes + foreign keys
    python migrate.py verify            # compare row counts
    python migrate.py reset             # forget resume state (start fresh)

Re-running any command is safe: completed tables are skipped, interrupted
tables resume from their last committed batch.
"""

import argparse
import sys
import time
from datetime import datetime, timezone

import psycopg2
import pymysql

import config
import data as datamod
import schema
from utils import State, get_logger, fmt_count, q

log = get_logger()


def _retry(what, fn, attempts=5, base=2.0):
    for i in range(1, attempts + 1):
        try:
            return fn()
        except (psycopg2.OperationalError, pymysql.err.OperationalError,
                OSError) as e:
            if i == attempts:
                raise
            wait = base ** i
            log.warning("%s attempt %d/%d failed (%s) -- retrying in %.1fs",
                        what, i, attempts, e.__class__.__name__, wait)
            time.sleep(wait)


def connect_pg():
    def _open():
        conn = psycopg2.connect(connect_timeout=15, **config.POSTGRES)
        conn.set_session(readonly=True, autocommit=True)
        return conn
    return _retry("PostgreSQL connect", _open)


def connect_my():
    def _open():
        return pymysql.connect(
            **config.MYSQL,
            autocommit=False,
            local_infile=False,
            connect_timeout=15,
            max_allowed_packet=64 * 1024 * 1024,
        )
    return _retry("MySQL connect", _open)


# ---------------------------------------------------------------------------
# Phases
# ---------------------------------------------------------------------------


def phase_schema(pg, my, tables, enums, key_cols, state, report):
    log.info("=== Phase 1: creating %d MySQL tables ===", len(tables))
    warnings = report["warnings"]
    with my.cursor() as cur:
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for t in tables:
            ddl = schema.build_create_table(pg, t, enums, warnings, key_cols[t])
            log.debug("DDL for %s:\n%s", t, ddl)
            cur.execute(ddl)
            log.info("created table %s", t)
    my.commit()
    state.data["schema_done"] = True
    state.save()


def phase_data(pg, my, tables, state, report):
    log.info("=== Phase 2: copying data (batch size %s) ===",
             fmt_count(config.BATCH_SIZE))
    datamod.copy_all(pg, my, tables, state, report)


def phase_constraints(pg, my, tables, enums, fks, key_cols, state, report):
    log.info("=== Phase 3: indexes and foreign keys ===")
    warnings = report["warnings"]

    with my.cursor() as cur:
        for t in tables:
            for stmt in schema.build_indexes(pg, t, enums, warnings, key_cols[t]):
                try:
                    cur.execute(stmt)
                except pymysql.err.OperationalError as e:
                    if e.args and e.args[0] == 1061:  # duplicate index name
                        continue
                    warnings.append(f"index on {t} failed: {e}")
                    log.warning("index on %s failed: %s", t, e)
        my.commit()

        for stmt in schema.build_foreign_keys(fks, tables):
            try:
                cur.execute(stmt)
            except pymysql.err.OperationalError as e:
                if e.args and e.args[0] == 1826:  # duplicate FK name
                    continue
                warnings.append(f"foreign key failed: {stmt} -> {e}")
                log.error("FK failed: %s -> %s", stmt, e)
        my.commit()

    state.data["fks_done"] = True
    state.save()
    log.info("constraints applied (%d foreign keys)", len(fks))


def phase_verify(pg, my, tables, report):
    log.info("=== Phase 4: verification ===")
    return datamod.verify(pg, my, tables, report)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------


def write_report(report, elapsed):
    lines = [
        "# PostgreSQL -> MySQL Migration Report",
        "",
        f"- **Date:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"- **Source:** postgres://{config.POSTGRES['host']}:{config.POSTGRES['port']}"
        f"/{config.POSTGRES['dbname']} (schema `{config.PG_SCHEMA}`)",
        f"- **Target:** mysql://{config.MYSQL['host']}:{config.MYSQL['port']}"
        f"/{config.MYSQL['database']}",
        f"- **Duration:** {elapsed:.1f}s",
        f"- **Tables:** {len(report['tables'])}",
        "",
        "## Tables",
        "",
        "| Table | Source rows | Target rows | Status |",
        "|---|---:|---:|---|",
    ]
    for t in sorted(report["tables"]):
        info = report["tables"][t]
        src = info.get("source_rows", "?")
        dst = info.get("target_rows", info.get("copied_rows", "?"))
        if "verified" in info:
            status = "OK" if info["verified"] else "**MISMATCH**"
        else:
            status = "copied (not verified)"
        lines.append(f"| {t} | {src} | {dst} | {status} |")

    lines += ["", "## Warnings", ""]
    if report["warnings"]:
        lines += [f"- {w}" for w in report["warnings"]]
    else:
        lines.append("_None._")
    lines.append("")

    with open(config.REPORT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    log.info("report written to %s", config.REPORT_FILE)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(description="PostgreSQL -> MySQL migration")
    parser.add_argument(
        "command",
        choices=["all", "schema", "data", "constraints", "verify", "drop", "reset"],
    )
    args = parser.parse_args()

    state = State()
    if args.command == "reset":
        state.reset()
        log.info("resume state cleared")
        return 0

    started = time.monotonic()
    pg = connect_pg()
    my = connect_my()
    try:
        tables = schema.get_tables(pg)
        if not tables:
            log.error("no tables found in schema '%s'", config.PG_SCHEMA)
            return 1
        enums = schema.get_enums(pg)
        fks = schema.get_foreign_keys(pg)
        tables = schema.order_tables(tables, fks)
        key_cols = schema.key_columns_by_table(pg, tables, fks)
        log.info("discovered %d tables, %d enum types, %d foreign keys",
                 len(tables), len(enums), len(fks))

        if args.command == "drop":
            log.info("dropping %d tables from MySQL target", len(tables))
            with my.cursor() as cur:
                cur.execute("SET FOREIGN_KEY_CHECKS=0")
                for t in reversed(tables):
                    cur.execute(f"DROP TABLE IF EXISTS {q(t)}")
                cur.execute("SET FOREIGN_KEY_CHECKS=1")
            my.commit()
            state.reset()
            log.info("target tables dropped, resume state cleared")
            return 0

        report = {"tables": {t: {} for t in tables}, "warnings": []}

        ok = True
        if args.command in ("all", "schema"):
            phase_schema(pg, my, tables, enums, key_cols, state, report)
        if args.command in ("all", "data"):
            if not state.data.get("schema_done"):
                log.error("schema not created yet -- run 'schema' first")
                return 1
            phase_data(pg, my, tables, state, report)
        if args.command in ("all", "constraints"):
            phase_constraints(pg, my, tables, enums, fks, key_cols, state, report)
        if args.command in ("all", "verify"):
            ok = phase_verify(pg, my, tables, report)

        write_report(report, time.monotonic() - started)
        if report["warnings"]:
            log.warning("%d warnings -- see %s",
                        len(report["warnings"]), config.REPORT_FILE)
        if not ok:
            log.error("VERIFICATION FAILED: row count mismatches detected")
            return 2
        log.info("done in %.1fs", time.monotonic() - started)
        return 0
    except KeyboardInterrupt:
        log.warning("interrupted -- progress saved, rerun the same command to resume")
        return 130
    finally:
        pg.close()
        my.close()


if __name__ == "__main__":
    sys.exit(main())
