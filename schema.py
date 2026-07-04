"""
PostgreSQL schema introspection and MySQL DDL generation.

Introspects: tables, columns, primary keys, foreign keys, unique constraints,
indexes, enum types, sequences/identity columns.
"""

from collections import defaultdict, deque

import config
import typemap as tmap
from utils import q, qp

S = config.PG_SCHEMA


# ---------------------------------------------------------------------------
# Introspection
# ---------------------------------------------------------------------------


def get_tables(pg) -> list:
    """Ordinary tables in the target schema, honouring include/exclude lists."""
    with pg.cursor() as cur:
        cur.execute(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = %s
            ORDER BY tablename
            """,
            (S,),
        )
        tables = [r[0] for r in cur.fetchall()]
    if config.INCLUDE_TABLES:
        tables = [t for t in tables if t in config.INCLUDE_TABLES]
    return [t for t in tables if t not in config.EXCLUDE_TABLES]


def get_enums(pg) -> dict:
    """{enum_type_name: [labels in declared order]}"""
    with pg.cursor() as cur:
        cur.execute(
            """
            SELECT t.typname, e.enumlabel
            FROM pg_type t
            JOIN pg_enum e ON e.enumtypid = t.oid
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE n.nspname = %s
            ORDER BY t.typname, e.enumsortorder
            """,
            (S,),
        )
        enums = defaultdict(list)
        for typname, label in cur.fetchall():
            enums[typname].append(label)
    return dict(enums)


def get_columns(pg, table: str) -> list:
    with pg.cursor() as cur:
        cur.execute(
            """
            SELECT c.column_name, c.data_type, c.udt_name,
                   c.character_maximum_length, c.numeric_precision,
                   c.numeric_scale, c.is_nullable, c.column_default,
                   c.is_identity
            FROM information_schema.columns c
            WHERE c.table_schema = %s AND c.table_name = %s
            ORDER BY c.ordinal_position
            """,
            (S, table),
        )
        cols = []
        for r in cur.fetchall():
            cols.append(
                {
                    "table": table,
                    "name": r[0],
                    "data_type": r[1],
                    "udt_name": r[2],
                    "char_max_len": r[3],
                    "num_precision": r[4],
                    "num_scale": r[5],
                    "nullable": r[6] == "YES",
                    "default": r[7],
                    "identity": r[8] == "YES",
                }
            )
    return cols


def get_primary_key(pg, table: str) -> list:
    with pg.cursor() as cur:
        cur.execute(
            """
            SELECT a.attname
            FROM pg_index i
            JOIN pg_class c ON c.oid = i.indrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_attribute a ON a.attrelid = c.oid
                                AND a.attnum = ANY (i.indkey)
            WHERE n.nspname = %s AND c.relname = %s AND i.indisprimary
            ORDER BY array_position(i.indkey, a.attnum)
            """,
            (S, table),
        )
        return [r[0] for r in cur.fetchall()]


def get_foreign_keys(pg) -> list:
    """All FKs in the schema: constraint, table, columns, ref table/columns, rules."""
    with pg.cursor() as cur:
        cur.execute(
            """
            SELECT tc.constraint_name, tc.table_name,
                   kcu.column_name, ccu.table_name, ccu.column_name,
                   rc.update_rule, rc.delete_rule, kcu.ordinal_position
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON kcu.constraint_name = tc.constraint_name
             AND kcu.constraint_schema = tc.constraint_schema
            JOIN information_schema.referential_constraints rc
              ON rc.constraint_name = tc.constraint_name
             AND rc.constraint_schema = tc.constraint_schema
            JOIN information_schema.constraint_column_usage ccu
              ON ccu.constraint_name = rc.unique_constraint_name
             AND ccu.constraint_schema = rc.unique_constraint_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_schema = %s
            ORDER BY tc.constraint_name, kcu.ordinal_position
            """,
            (S,),
        )
        fks = {}
        for name, table, col, rtable, rcol, upd, del_, _pos in cur.fetchall():
            fk = fks.setdefault(
                name,
                {
                    "name": name,
                    "table": table,
                    "columns": [],
                    "ref_table": rtable,
                    "ref_columns": [],
                    "on_update": upd,
                    "on_delete": del_,
                },
            )
            if col not in fk["columns"]:
                fk["columns"].append(col)
            if rcol not in fk["ref_columns"]:
                fk["ref_columns"].append(rcol)
    return list(fks.values())


def get_indexes(pg, table: str) -> list:
    """Non-primary indexes: name, columns, uniqueness. Expression indexes skipped."""
    with pg.cursor() as cur:
        cur.execute(
            """
            SELECT i.relname, ix.indisunique,
                   array_agg(a.attname ORDER BY array_position(ix.indkey, a.attnum)),
                   pg_get_expr(ix.indexprs, ix.indrelid) IS NOT NULL,
                   pg_get_expr(ix.indpred, ix.indrelid) IS NOT NULL
            FROM pg_index ix
            JOIN pg_class i ON i.oid = ix.indexrelid
            JOIN pg_class t ON t.oid = ix.indrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            LEFT JOIN pg_attribute a ON a.attrelid = t.oid
                                     AND a.attnum = ANY (ix.indkey)
            WHERE n.nspname = %s AND t.relname = %s AND NOT ix.indisprimary
            GROUP BY i.relname, ix.indisunique, ix.indexprs, ix.indrelid, ix.indpred
            """,
            (S, table),
        )
        out = []
        for name, unique, cols, has_expr, is_partial in cur.fetchall():
            out.append(
                {
                    "name": name,
                    "unique": unique,
                    "columns": [c for c in (cols or []) if c],
                    "expression": has_expr,
                    "partial": is_partial,
                }
            )
    return out


def get_row_count(pg, table: str) -> int:
    with pg.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {qp(S)}.{qp(table)}")
        return cur.fetchone()[0]


# ---------------------------------------------------------------------------
# FK-aware ordering (topological sort; cycles broken and reported)
# ---------------------------------------------------------------------------


def order_tables(tables: list, fks: list) -> list:
    """Parents first so FKs can be validated table-by-table if desired."""
    tset = set(tables)
    deps = defaultdict(set)  # table -> tables it references
    for fk in fks:
        if fk["table"] in tset and fk["ref_table"] in tset:
            if fk["table"] != fk["ref_table"]:
                deps[fk["table"]].add(fk["ref_table"])

    indeg = {t: len(deps[t]) for t in tables}
    rev = defaultdict(set)
    for t, parents in deps.items():
        for p in parents:
            rev[p].add(t)

    queue = deque(sorted(t for t in tables if indeg[t] == 0))
    ordered = []
    while queue:
        t = queue.popleft()
        ordered.append(t)
        for child in sorted(rev[t]):
            indeg[child] -= 1
            if indeg[child] == 0:
                queue.append(child)

    # FK cycles (self-references, mutual references): append remainder as-is.
    remainder = [t for t in tables if t not in set(ordered)]
    return ordered + remainder


# ---------------------------------------------------------------------------
# MySQL DDL generation
# ---------------------------------------------------------------------------

# Types MySQL cannot use as a PK/FK column without a key length.
_TEXTY = ("LONGTEXT", "MEDIUMTEXT", "TEXT", "TINYTEXT", "LONGBLOB", "BLOB", "JSON")


def key_columns_by_table(pg, tables: list, fks: list) -> dict:
    """{table: set of column names that appear in a PK or on either side of a FK}."""
    kc = {t: set(get_primary_key(pg, t)) for t in tables}
    for fk in fks:
        if fk["table"] in kc:
            kc[fk["table"]].update(fk["columns"])
        if fk["ref_table"] in kc:
            kc[fk["ref_table"]].update(fk["ref_columns"])
    return kc


def effective_type(col: dict, enums: dict, key_cols: set, warnings: list) -> str:
    """map_type(), but key columns can never be TEXT/BLOB -> VARCHAR(255)."""
    mysql_type = tmap.map_type(col, enums, warnings)
    if col["name"] in key_cols and any(mysql_type.startswith(t) for t in _TEXTY):
        warnings.append(
            f"{col['table']}.{col['name']}: {mysql_type} not usable as PK/FK "
            f"in MySQL -> VARCHAR(255)"
        )
        return "VARCHAR(255)"
    return mysql_type


def build_create_table(pg, table: str, enums: dict, warnings: list,
                       key_cols: set = frozenset()) -> str:
    cols = get_columns(pg, table)
    pk = get_primary_key(pg, table)

    lines = []
    for col in cols:
        mysql_type = effective_type(col, enums, key_cols, warnings)
        parts = [q(col["name"]), mysql_type]

        is_serial = col["identity"] or (
            col["default"] and "nextval(" in col["default"]
        )
        if not col["nullable"]:
            parts.append("NOT NULL")
        if is_serial and len(pk) == 1 and pk[0] == col["name"]:
            parts.append("AUTO_INCREMENT")
        elif is_serial:
            warnings.append(
                f"{table}.{col['name']}: sequence default dropped "
                f"(AUTO_INCREMENT only valid on single-column PK)"
            )
        else:
            default = tmap.map_default(
                col["default"], mysql_type, warnings, f"{table}.{col['name']}"
            )
            if default is not None:
                parts.append(f"DEFAULT {default}")
        lines.append("  " + " ".join(parts))

    if pk:
        lines.append("  PRIMARY KEY (" + ", ".join(q(c) for c in pk) + ")")
    else:
        warnings.append(f"{table}: no primary key (resume falls back to full restart)")

    body = ",\n".join(lines)
    return (
        f"CREATE TABLE IF NOT EXISTS {q(table)} (\n{body}\n) "
        f"ENGINE={config.MYSQL_ENGINE} "
        f"DEFAULT CHARSET={config.MYSQL_CHARSET} "
        f"COLLATE={config.MYSQL_COLLATION}"
    )


# Types that need a key prefix length in MySQL indexes.
_PREFIX_TYPES = ("LONGTEXT", "MEDIUMTEXT", "TEXT", "LONGBLOB", "BLOB", "JSON")


def build_indexes(pg, table: str, enums: dict, warnings: list,
                  key_cols: set = frozenset()) -> list:
    """ALTER TABLE ... ADD INDEX statements for one table."""
    cols = {
        c["name"]: effective_type(c, enums, key_cols, [])
        for c in get_columns(pg, table)
    }
    stmts = []
    for ix in get_indexes(pg, table):
        label = f"{table}.{ix['name']}"
        if ix["expression"]:
            warnings.append(f"{label}: expression index skipped (recreate manually)")
            continue
        if ix["partial"]:
            warnings.append(f"{label}: partial index created WITHOUT its WHERE filter")
        if not ix["columns"]:
            continue

        parts = []
        skip = False
        for c in ix["columns"]:
            mysql_type = cols.get(c, "")
            if mysql_type == "JSON":
                warnings.append(f"{label}: JSON column '{c}' not indexable, skipped")
                skip = True
                break
            if any(mysql_type.startswith(t) for t in _PREFIX_TYPES):
                parts.append(f"{q(c)}(191)")  # prefix index for TEXT/BLOB
            else:
                parts.append(q(c))
        if skip:
            continue

        name = ix["name"][:64]
        kind = "UNIQUE INDEX" if ix["unique"] else "INDEX"
        stmts.append(
            f"ALTER TABLE {q(table)} ADD {kind} {q(name)} ({', '.join(parts)})"
        )
    return stmts


def build_foreign_keys(fks: list, tables: list) -> list:
    """ALTER TABLE ... ADD CONSTRAINT statements, applied after data copy."""
    tset = set(tables)
    stmts = []
    for fk in fks:
        if fk["table"] not in tset or fk["ref_table"] not in tset:
            continue
        cols = ", ".join(q(c) for c in fk["columns"])
        rcols = ", ".join(q(c) for c in fk["ref_columns"])
        name = fk["name"][:64]
        stmt = (
            f"ALTER TABLE {q(fk['table'])} "
            f"ADD CONSTRAINT {q(name)} FOREIGN KEY ({cols}) "
            f"REFERENCES {q(fk['ref_table'])} ({rcols})"
        )
        if fk["on_delete"] and fk["on_delete"] != "NO ACTION":
            stmt += f" ON DELETE {fk['on_delete']}"
        if fk["on_update"] and fk["on_update"] != "NO ACTION":
            stmt += f" ON UPDATE {fk['on_update']}"
        stmts.append(stmt)
    return stmts
