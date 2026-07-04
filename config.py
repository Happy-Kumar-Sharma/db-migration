"""
Migration configuration.

All settings can be overridden with environment variables so credentials
never have to live in the file (PG_HOST, PG_PORT, ... MY_HOST, MY_PORT, ...).

Tip: copy the exact host/port/db/user values from your DBeaver connection
properties (right-click connection -> Edit Connection).
"""

import os

# ---------------------------------------------------------------------------
# PostgreSQL (source)
# ---------------------------------------------------------------------------
POSTGRES = {
    "host": os.getenv("PG_HOST", "localhost"),
    "port": int(os.getenv("PG_PORT", "5432")),
    "dbname": os.getenv("PG_DATABASE", "postgres"),
    "user": os.getenv("PG_USER", "postgres"),
    "password": os.getenv("PG_PASSWORD", " postgres"),
}

# Schema to migrate. "public" is the default for most databases.
PG_SCHEMA = os.getenv("PG_SCHEMA", "public")

# ---------------------------------------------------------------------------
# MySQL (target)
# ---------------------------------------------------------------------------
MYSQL = {
    "host": os.getenv("MY_HOST", "[IP_ADDRESS]"),
    "port": int(os.getenv("MY_PORT", "3306")),
    "database": os.getenv("MY_DATABASE", "question_bank"),
    "user": os.getenv("MY_USER", "question_bank"),
    "password": os.getenv("MY_PASSWORD", "question_bank"),
    "charset": "utf8mb4",
}

# ---------------------------------------------------------------------------
# Behaviour
# ---------------------------------------------------------------------------
# Rows fetched from PostgreSQL / inserted into MySQL per round trip.
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "10000"))

# Tables to skip entirely (e.g. alembic_version, django_migrations).
EXCLUDE_TABLES: set = set(
    t.strip() for t in os.getenv("EXCLUDE_TABLES", "").split(",") if t.strip()
)

# If non-empty, migrate ONLY these tables.
INCLUDE_TABLES: set = set(
    t.strip() for t in os.getenv("INCLUDE_TABLES", "").split(",") if t.strip()
)

# MySQL table defaults
MYSQL_ENGINE = "InnoDB"
MYSQL_CHARSET = "utf8mb4"
MYSQL_COLLATION = "utf8mb4_unicode_ci"

# Where progress/resume state and the report are written.
STATE_FILE = os.getenv("STATE_FILE", "migration_state.json")
REPORT_FILE = os.getenv("REPORT_FILE", "migration_report.md")
LOG_FILE = os.getenv("LOG_FILE", "migration.log")
