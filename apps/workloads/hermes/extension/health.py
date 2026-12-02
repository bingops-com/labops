"""Readiness without printing session data, prompts or credentials."""
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

try:
    path = Path(os.environ.get("HERMES_HOME", "/opt/data")) / "daily-briefing/state.sqlite3"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        row = db.execute("SELECT value FROM meta WHERE key='runtime_health'").fetchone()
    health = json.loads(row[0]) if row else {}
    raise SystemExit(0 if health.get("ok") and time.time()-health.get("last_tick", 0) < 120 else 1)
except (OSError, sqlite3.Error, ValueError, TypeError):
    raise SystemExit(1)
