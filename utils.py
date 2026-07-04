"""Logging, identifier quoting and resume-state persistence."""

import json
import logging
import os
import sys
import tempfile

import config

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def get_logger(name: str = "migrate") -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG)

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s")

    fh = logging.FileHandler(config.LOG_FILE, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.INFO)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    return logger


# ---------------------------------------------------------------------------
# Identifier quoting
# ---------------------------------------------------------------------------


def q(identifier: str) -> str:
    """Quote a MySQL identifier (backticks)."""
    return "`" + identifier.replace("`", "``") + "`"


def qp(identifier: str) -> str:
    """Quote a PostgreSQL identifier (double quotes)."""
    return '"' + identifier.replace('"', '""') + '"'


# ---------------------------------------------------------------------------
# Resume state
#
# Shape:
# {
#   "schema_done": true,
#   "fks_done": false,
#   "tables": {
#     "orders": {"status": "done", "rows_copied": 120000},
#     "items":  {"status": "in_progress", "rows_copied": 40000, "last_pk": 40213}
#   }
# }
# ---------------------------------------------------------------------------


class State:
    def __init__(self, path: str = None):
        self.path = path or config.STATE_FILE
        self.data = {"schema_done": False, "fks_done": False, "tables": {}}
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as f:
                self.data = json.load(f)

    def save(self):
        # Atomic write so an interruption never corrupts the state file.
        fd, tmp = tempfile.mkstemp(
            dir=os.path.dirname(os.path.abspath(self.path)) or ".",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, default=str)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    # -- table helpers ------------------------------------------------------

    def table(self, name: str) -> dict:
        return self.data["tables"].setdefault(
            name, {"status": "pending", "rows_copied": 0, "last_pk": None}
        )

    def mark_table(self, name: str, **updates):
        self.table(name).update(updates)
        self.save()

    def reset(self):
        self.data = {"schema_done": False, "fks_done": False, "tables": {}}
        self.save()


def fmt_count(n: int) -> str:
    return f"{n:,}"
