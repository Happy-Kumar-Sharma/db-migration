"""
PostgreSQL -> MySQL type mapping and value conversion.

Two responsibilities:
  1. map_type()      : column DDL type for the MySQL CREATE TABLE
  2. convert_value() : per-row Python value conversion during data copy
"""

import datetime
import json
import uuid
from decimal import Decimal

# ---------------------------------------------------------------------------
# DDL type mapping
# ---------------------------------------------------------------------------

# Direct name-for-name mappings (data_type from information_schema, lowercase).
_SIMPLE = {
    "smallint": "SMALLINT",
    "integer": "INT",
    "bigint": "BIGINT",
    "real": "FLOAT",
    "double precision": "DOUBLE",
    "money": "DECIMAL(19,2)",
    "boolean": "TINYINT(1)",
    "uuid": "CHAR(36)",
    "json": "JSON",
    "jsonb": "JSON",
    "bytea": "LONGBLOB",
    "text": "LONGTEXT",
    "date": "DATE",
    "interval": "VARCHAR(64)",
    "inet": "VARCHAR(45)",
    "cidr": "VARCHAR(45)",
    "macaddr": "VARCHAR(17)",
    "macaddr8": "VARCHAR(23)",
    "xml": "LONGTEXT",
    "citext": "LONGTEXT",
    "tsvector": "LONGTEXT",
    "bit": "BIT",
    "point": "TEXT",
    "line": "TEXT",
    "lseg": "TEXT",
    "box": "TEXT",
    "path": "TEXT",
    "polygon": "TEXT",
    "circle": "TEXT",
    "oid": "BIGINT UNSIGNED",
}


def map_type(col: dict, enums: dict, warnings: list) -> str:
    """
    Map one PostgreSQL column (dict from schema.get_columns) to a MySQL
    column type string.

    col keys: data_type, udt_name, char_max_len, num_precision, num_scale
    enums   : {enum_type_name: [labels...]}
    """
    dt = col["data_type"].lower()
    udt = (col["udt_name"] or "").lower()
    table_col = f"{col['table']}.{col['name']}"

    # Arrays -> JSON (values are converted to JSON lists during copy)
    if dt == "array":
        warnings.append(
            f"{table_col}: array type '{udt}' mapped to JSON "
            f"(values stored as JSON lists)"
        )
        return "JSON"

    # User-defined types: enums map to MySQL ENUM, anything else falls back
    if dt == "user-defined":
        if udt in enums:
            labels = ", ".join("'" + l.replace("'", "''") + "'" for l in enums[udt])
            return f"ENUM({labels})"
        warnings.append(f"{table_col}: unknown user-defined type '{udt}' -> LONGTEXT")
        return "LONGTEXT"

    if dt in ("character varying", "varchar"):
        n = col["char_max_len"]
        if n is None:
            return "LONGTEXT"  # unbounded varchar
        return f"VARCHAR({n})" if n <= 16383 else "LONGTEXT"

    if dt in ("character", "char"):
        n = col["char_max_len"] or 1
        return f"CHAR({n})" if n <= 255 else "TEXT"

    if dt == "numeric":
        p, s = col["num_precision"], col["num_scale"]
        if p is None:  # unconstrained numeric
            return "DECIMAL(38,10)"
        p = min(p, 65)
        s = min(s or 0, 30, p)
        return f"DECIMAL({p},{s})"

    if dt.startswith("timestamp"):
        # DATETIME(6), not TIMESTAMP: no 1970..2038 range limit, no implicit
        # timezone conversion. timestamptz values are normalised to UTC on copy.
        return "DATETIME(6)"

    if dt.startswith("time"):
        return "TIME(6)"

    if dt == "bit varying":
        n = col["char_max_len"] or 64
        return f"BIT({min(n, 64)})"

    if dt in _SIMPLE:
        return _SIMPLE[dt]
    if udt in _SIMPLE:
        return _SIMPLE[udt]

    warnings.append(f"{table_col}: unmapped type '{dt}' ({udt}) -> LONGTEXT")
    return "LONGTEXT"


# ---------------------------------------------------------------------------
# Default-expression translation (best effort; complex defaults are dropped)
# ---------------------------------------------------------------------------


def map_default(default: str, mysql_type: str, warnings: list, table_col: str):
    """Return a MySQL DEFAULT clause fragment or None."""
    if default is None:
        return None
    d = default.strip()

    # Sequences are handled via AUTO_INCREMENT, never as DEFAULT.
    if "nextval(" in d:
        return None

    low = d.lower()
    if low in ("now()", "current_timestamp", "transaction_timestamp()",
               "statement_timestamp()", "clock_timestamp()"):
        return "CURRENT_TIMESTAMP(6)" if mysql_type.startswith("DATETIME") else None
    if low == "current_date":
        return None  # not supported as a MySQL literal default
    if low in ("true", "false"):
        return "1" if low == "true" else "0"
    if low.startswith("gen_random_uuid") or low.startswith("uuid_generate"):
        warnings.append(f"{table_col}: UUID default dropped (generate in app layer)")
        return None

    # Strip PostgreSQL casts:  'foo'::character varying  ->  'foo'
    if "::" in d:
        d = d.split("::", 1)[0].strip()

    # Plain numeric literal
    try:
        float(d)
        return d
    except ValueError:
        pass

    # Quoted string literal
    if d.startswith("'") and d.endswith("'"):
        if mysql_type in ("JSON", "LONGTEXT", "TEXT", "LONGBLOB", "MEDIUMTEXT"):
            return None  # BLOB/TEXT/JSON columns can't have literal defaults
        return d

    warnings.append(f"{table_col}: default '{default}' not translatable, dropped")
    return None


# ---------------------------------------------------------------------------
# Value conversion (row data)
# ---------------------------------------------------------------------------


def _jsonable(v):
    """Make array elements JSON-serialisable."""
    if isinstance(v, (uuid.UUID, datetime.datetime, datetime.date, datetime.time)):
        return str(v)
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (bytes, memoryview)):
        return bytes(v).hex()
    if isinstance(v, list):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    return v


def convert_value(v):
    """Convert one PostgreSQL-driver value into something PyMySQL accepts."""
    if v is None:
        return None
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, memoryview):
        return bytes(v)
    if isinstance(v, (dict, list)):  # jsonb/json/arrays
        return json.dumps(_jsonable(v), ensure_ascii=False, default=str)
    if isinstance(v, datetime.datetime):
        if v.tzinfo is not None:  # timestamptz -> naive UTC
            v = v.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return v
    if isinstance(v, datetime.time):
        if v.tzinfo is not None:
            v = v.replace(tzinfo=None)
        return v
    if isinstance(v, datetime.timedelta):  # interval -> string
        return str(v)
    return v


def convert_row(row):
    return tuple(convert_value(v) for v in row)
