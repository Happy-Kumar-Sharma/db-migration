# PostgreSQL → MySQL Migration Tool

Migrates a full PostgreSQL schema (structure + data) to MySQL:

- Discovers every table automatically
- Converts types: JSONB→JSON, UUID→CHAR(36), arrays→JSON, enums→ENUM,
  BOOLEAN→TINYINT(1), TIMESTAMPTZ→DATETIME(6) (normalised to UTC), BYTEA→LONGBLOB
- Preserves primary keys, foreign keys (with ON DELETE/UPDATE rules), indexes
- Copies data in batches of 10,000 with per-table progress bars
- **Resumable**: interrupt at any point, rerun the same command, it continues
- Verifies row counts and writes `migration_report.md`

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Configure connections via environment variables (copy values from your
DBeaver connection properties — right-click connection → *Edit Connection*):

```bash
export PG_HOST=localhost PG_PORT=5432 PG_DATABASE=mydb PG_USER=postgres PG_PASSWORD=...
export MY_HOST=localhost MY_PORT=3306 MY_DATABASE=mydb MY_USER=root MY_PASSWORD=...
```

Create the target MySQL database first (in DBeaver or the shell):

```sql
CREATE DATABASE mydb CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

## Run

```bash
python migrate.py all          # everything: schema → data → constraints → verify
```

Or phase by phase:

```bash
python migrate.py schema       # create tables in MySQL
python migrate.py data         # copy rows (resumes automatically)
python migrate.py constraints  # add indexes + foreign keys
python migrate.py verify       # compare row counts
python migrate.py reset        # clear resume state to start over
```

Useful options (env vars): `BATCH_SIZE=20000`, `PG_SCHEMA=public`,
`EXCLUDE_TABLES=audit_log,tmp_stuff`, `INCLUDE_TABLES=users,orders`.

## Resume behaviour

Progress is checkpointed to `migration_state.json` after every committed
batch. On rerun:

- tables marked done are skipped
- tables with a single-column integer PK resume exactly via keyset pagination
- tables with other PKs resume via ORDER BY + OFFSET
- tables with **no PK** are truncated and restarted (only that table)

## Verifying with DBeaver

After the run, connect DBeaver to both databases and spot-check:

1. Compare table lists side by side (schema tree)
2. Row counts are in `migration_report.md`; re-check any table with
   `SELECT COUNT(*)`
3. Sample JSON/UUID/enum columns to confirm value fidelity
4. ER diagram view (double-click schema → *ER Diagram*) to confirm FKs came over

## Known limitations (by design — review the report warnings)

- Views, triggers, functions, and CHECK constraints are **not** migrated
- Expression indexes are skipped; partial indexes lose their WHERE filter
- Sequences become AUTO_INCREMENT only on single-column integer PKs
- Arrays are stored as JSON — application queries on them need rewriting
- `gen_random_uuid()` defaults are dropped (MySQL 8 can't express them as
  literal defaults) — generate UUIDs in the application layer
