"""
Batched data copy PostgreSQL -> MySQL with progress bars and resume.

Resume strategy per table:
  * single-column integer PK  -> keyset pagination (WHERE pk > last_pk),
                                 exact resume even after a hard kill
  * single/multi-column PK    -> ORDER BY pk + OFFSET rows_copied
  * no PK                     -> table is truncated and restarted on resume
"""

from tqdm import tqdm

import config
import schema
import typemap as tmap
from utils import get_logger, q, qp, fmt_count

log = get_logger()

_INT_TYPES = {"smallint", "integer", "bigint"}


def _resume_mode(cols: list, pk: list) -> str:
    if not pk:
        return "restart"
    if len(pk) == 1:
        pk_col = next((c for c in cols if c["name"] == pk[0]), None)
        if pk_col and pk_col["data_type"].lower() in _INT_TYPES:
            return "keyset"
    return "offset"


def copy_table(pg, my, table: str, state, report: dict) -> int:
    """Copy one table. Returns rows copied in this run."""
    cols = schema.get_columns(pg, table)
    pk = schema.get_primary_key(pg, table)
    mode = _resume_mode(cols, pk)
    tstate = state.table(table)

    col_names = [c["name"] for c in cols]
    src_cols = ", ".join(qp(c) for c in col_names)
    src_table = f"{qp(config.PG_SCHEMA)}.{qp(table)}"

    total = schema.get_row_count(pg, table)
    report["tables"][table]["source_rows"] = total

    already = tstate.get("rows_copied", 0)
    last_pk = tstate.get("last_pk")

    # A table interrupted mid-copy without a usable resume anchor: start over.
    if tstate["status"] == "in_progress" and mode == "restart" and already:
        log.warning("%s: no PK, cannot resume mid-table -> truncating and restarting", table)
        with my.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS=0")
            cur.execute(f"TRUNCATE TABLE {q(table)}")
        my.commit()
        already, last_pk = 0, None
        state.mark_table(table, rows_copied=0, last_pk=None)

    state.mark_table(table, status="in_progress")

    # Build the batched SELECT
    order = ", ".join(qp(c) for c in pk) if pk else ""
    placeholders = ", ".join(["%s"] * len(col_names))
    insert_sql = (
        f"INSERT INTO {q(table)} ({', '.join(q(c) for c in col_names)}) "
        f"VALUES ({placeholders})"
    )

    pk_index = col_names.index(pk[0]) if mode == "keyset" else None
    copied_this_run = 0

    bar = tqdm(
        total=total, initial=already, unit="rows",
        desc=f"{table:<30.30}", ncols=100,
    )
    try:
        offset = already
        while True:
            with pg.cursor() as cur:
                if mode == "keyset":
                    if last_pk is None:
                        cur.execute(
                            f"SELECT {src_cols} FROM {src_table} "
                            f"ORDER BY {qp(pk[0])} LIMIT %s",
                            (config.BATCH_SIZE,),
                        )
                    else:
                        cur.execute(
                            f"SELECT {src_cols} FROM {src_table} "
                            f"WHERE {qp(pk[0])} > %s "
                            f"ORDER BY {qp(pk[0])} LIMIT %s",
                            (last_pk, config.BATCH_SIZE),
                        )
                elif mode == "offset":
                    cur.execute(
                        f"SELECT {src_cols} FROM {src_table} "
                        f"ORDER BY {order} LIMIT %s OFFSET %s",
                        (config.BATCH_SIZE, offset),
                    )
                else:  # restart mode: plain scan, no resume anchor
                    cur.execute(
                        f"SELECT {src_cols} FROM {src_table} "
                        f"LIMIT %s OFFSET %s",
                        (config.BATCH_SIZE, offset),
                    )
                rows = cur.fetchall()

            if not rows:
                break

            converted = [tmap.convert_row(r) for r in rows]
            with my.cursor() as mcur:
                mcur.executemany(insert_sql, converted)
            my.commit()

            n = len(rows)
            offset += n
            copied_this_run += n
            if mode == "keyset":
                last_pk = rows[-1][pk_index]
            bar.update(n)

            # Persist the checkpoint only AFTER the MySQL commit succeeded.
            state.mark_table(
                table,
                rows_copied=already + copied_this_run,
                last_pk=last_pk if mode == "keyset" else None,
            )

            if n < config.BATCH_SIZE:
                break
    finally:
        bar.close()

    final = already + copied_this_run
    state.mark_table(table, status="done", rows_copied=final)
    report["tables"][table]["copied_rows"] = final
    return copied_this_run


def copy_all(pg, my, tables: list, state, report: dict):
    """Copy every table, skipping ones already marked done in the state file."""
    with my.cursor() as cur:
        # Speed + safety: children may be copied before parents, and strict
        # zero-date / truncation behaviour should fail loudly, not mangle data.
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        cur.execute("SET UNIQUE_CHECKS=0")
        cur.execute("SET SESSION sql_mode='STRICT_ALL_TABLES,NO_ZERO_DATE'")
    my.commit()

    for i, table in enumerate(tables, 1):
        tstate = state.table(table)
        if tstate["status"] == "done":
            log.info("[%d/%d] %s already done (%s rows), skipping",
                     i, len(tables), table, fmt_count(tstate["rows_copied"]))
            report["tables"][table]["copied_rows"] = tstate["rows_copied"]
            report["tables"][table]["source_rows"] = schema.get_row_count(pg, table)
            continue
        log.info("[%d/%d] copying %s ...", i, len(tables), table)
        copy_table(pg, my, table, state, report)

    with my.cursor() as cur:
        cur.execute("SET UNIQUE_CHECKS=1")
        cur.execute("SET FOREIGN_KEY_CHECKS=1")
    my.commit()


def verify(pg, my, tables: list, report: dict) -> bool:
    """Compare row counts between source and target for every table."""
    ok = True
    for table in tables:
        src = schema.get_row_count(pg, table)
        with my.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM {q(table)}")
            dst = cur.fetchone()[0]
        match = src == dst
        ok &= match
        report["tables"][table].update(
            source_rows=src, target_rows=dst, verified=match
        )
        log.log(
            20 if match else 40,  # INFO / ERROR
            "verify %-30s source=%s target=%s %s",
            table, fmt_count(src), fmt_count(dst), "OK" if match else "MISMATCH",
        )
    return ok
