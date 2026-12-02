"""Readiness without printing session data, prompts or credentials."""
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from core import parse_yaml

try:
    path = Path(os.environ.get("HERMES_HOME", "/opt/data")) / "daily-briefing/state.sqlite3"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        keys = ["runtime_health"]
        config = parse_yaml(Path(os.environ.get("BRIEFING_CONFIG", "/etc/labops-briefings/briefings.yaml")).read_text())
        if config.get("production", {}).get("enabled", False):
            keys.append("production_health")
        for key in keys:
            row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            health = json.loads(row[0]) if row else {}
            if not health.get("ok") or time.time()-health.get("last_tick", 0) >= 120:
                raise SystemExit(1)
    raise SystemExit(0)
except (OSError, sqlite3.Error, ValueError, TypeError):
    raise SystemExit(1)
