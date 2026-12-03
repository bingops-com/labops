"""Authenticated Alertmanager intake and durable incident outbox, without model calls."""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

LABELS = {"cluster", "namespace", "alertname", "severity", "pod", "node", "job", "job_name", "instance", "service", "container", "cronjob", "name", "group", "component"}
ROUTES = {"critical", "infrastructure", "applications"}
MAX_BODY = 256 * 1024


def bounded(value, size=1500):
    return str(value or "")[:size]


def link(value):
    value = bounded(value, 512)
    parsed = urlsplit(value)
    return value if parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password else ""


def normalize(route, payload):
    if route not in ROUTES or payload.get("status") not in {"firing", "resolved"}:
        raise ValueError("invalid alert route/status")
    alerts = payload.get("alerts")
    if not isinstance(alerts, list) or not 1 <= len(alerts) <= 20:
        raise ValueError("expected 1–20 grouped alerts")
    labels = {key: bounded(value, 253) for key, value in payload.get("groupLabels", {}).items() if key in LABELS}
    if not labels.get("alertname"):
        raise ValueError("grouped alertname required")
    clean = []
    for alert in alerts:
        annotations = alert.get("annotations", {})
        clean.append(dict(labels={key: bounded(value, 253) for key, value in alert.get("labels", {}).items() if key in LABELS},
                          status=alert.get("status") if alert.get("status") in {"firing", "resolved"} else payload["status"],
                          summary=bounded(annotations.get("summary"), 300), description=bounded(annotations.get("description")),
                          runbook=link(annotations.get("runbook_url")), dashboard=link(annotations.get("dashboard_url")),
                          starts_at=bounded(alert.get("startsAt"), 64), ends_at=bounded(alert.get("endsAt"), 64),
                          fingerprint=bounded(alert.get("fingerprint"), 64)))
    clean.sort(key=lambda row: (row["fingerprint"], row["starts_at"]))
    data = dict(route=route, status=payload["status"], labels=labels, alerts=clean,
                truncated=max(0, int(payload.get("truncatedAlerts", 0))))
    ident = hashlib.sha256(json.dumps([route, labels], sort_keys=True).encode()).hexdigest()[:24]
    # Alertmanager renews endsAt on firing repeats; that alone is not a new event.
    digest_data = json.loads(json.dumps(data))
    if data["status"] == "firing":
        for alert in digest_data["alerts"]:
            alert.pop("ends_at", None)
    digest = hashlib.sha256(json.dumps(digest_data, sort_keys=True).encode()).hexdigest()
    return ident, data, digest


class Incidents:
    def __init__(self, store):
        self.store = store
        with store.db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS production_incidents(
                id TEXT PRIMARY KEY, cycle INTEGER NOT NULL, payload TEXT NOT NULL,
                digest TEXT NOT NULL, delivered_digest TEXT, created REAL NOT NULL, updated REAL NOT NULL,
                channel_id TEXT, message_id TEXT, thread_id TEXT, job_id TEXT);
              CREATE TABLE IF NOT EXISTS production_events(
                id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL, cycle INTEGER NOT NULL,
                payload TEXT NOT NULL, created REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS production_proposals(
                id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, cycle INTEGER NOT NULL,
                payload TEXT NOT NULL, created REAL NOT NULL, notified INTEGER NOT NULL DEFAULT 0,
                message_id TEXT, pr_url TEXT);
              CREATE TABLE IF NOT EXISTS production_actions(
                event_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, action TEXT NOT NULL,
                target TEXT NOT NULL, created REAL NOT NULL);
            """)
            if "last_received" not in {row[1] for row in db.execute("PRAGMA table_info(production_incidents)")}:
                db.execute("ALTER TABLE production_incidents ADD COLUMN last_received REAL NOT NULL DEFAULT 0")
                db.execute("UPDATE production_incidents SET last_received=updated")

    def accept(self, route, payload):
        ident, clean, digest = normalize(route, payload)
        now = time.time()
        with self.store.db() as db:
            row = db.execute("SELECT * FROM production_incidents WHERE id=?", (ident,)).fetchone()
            if row and row["digest"] == digest:
                db.execute("UPDATE production_incidents SET last_received=? WHERE id=?", (now, ident))
                return ident
            if not row and clean["status"] == "resolved":
                return ident  # No orphan resolved notification after a cold start.
            cycle = row["cycle"] if row else 1
            reopen = row and json.loads(row["payload"])["status"] == "resolved" and clean["status"] == "firing"
            if reopen:
                cycle += 1
            encoded = json.dumps(clean)
            if row:
                db.execute("UPDATE production_incidents SET payload=?,digest=?,updated=?,cycle=? WHERE id=?", (encoded, digest, now, cycle, ident))
                if reopen:
                    db.execute("UPDATE production_incidents SET delivered_digest=NULL,message_id=NULL,thread_id=NULL,job_id=NULL,created=? WHERE id=?", (now, ident))
            else:
                db.execute("INSERT INTO production_incidents(id,cycle,payload,digest,created,updated) VALUES(?,?,?,?,?,?)", (ident, cycle, encoded, digest, now, now))
            db.execute("INSERT INTO production_events(incident_id,cycle,payload,created) VALUES(?,?,?,?)", (ident, cycle, encoded, now))
            db.execute("UPDATE production_incidents SET last_received=? WHERE id=?", (now, ident))
        return ident

    def metrics(self):
        """Aggregate operational facts only; never labels, annotations or account data."""
        now = time.time()
        health = self.store.get("production_health", {})
        rows = self.pending()
        with self.store.db() as db:
            active = [dict(row) for row in db.execute("SELECT payload,last_received FROM production_incidents")
                      if json.loads(row["payload"])["status"] == "firing"]
            notices = [value['pending'] for row in db.execute("SELECT value FROM meta WHERE key LIKE 'production-notice:%'")
                       if (value := json.loads(row[0])).get('pending')]
        values = dict(
            hermes_production_worker_ok=int(bool(health.get("ok"))),
            hermes_production_heartbeat_timestamp_seconds=health.get("last_tick", 0),
            hermes_discord_pending_incidents=len(rows),
            hermes_discord_pending_notices=len(notices),
            hermes_discord_oldest_pending_seconds=max([now-row["updated"] for row in rows] or [0]),
            hermes_discord_oldest_notice_seconds=max([now-row['created'] for row in notices] or [0]),
            hermes_production_active_incidents=len(active),
            hermes_incident_oldest_receipt_age_seconds=max([now-row["last_received"] for row in active] or [0]),
            hermes_discord_delivery_errors_total=self.store.get("production_delivery_errors", 0))
        return "".join(f"# TYPE {name} {'counter' if name.endswith('_total') else 'gauge'}\n{name} {value}\n" for name, value in values.items())

    def get(self, ident):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM production_incidents WHERE id=?", (ident,)).fetchone()
            if not row:
                raise ValueError("incident unavailable")
            return dict(row, payload=json.loads(row["payload"]))

    def pending(self):
        with self.store.db() as db:
            return [self.get(row[0]) for row in db.execute("SELECT id FROM production_incidents WHERE delivered_digest IS NULL OR delivered_digest!=digest ORDER BY updated")]

    def delivered(self, incident, channel, message):
        with self.store.db() as db:
            # A resolved update received during a send remains pending.
            db.execute("UPDATE production_incidents SET delivered_digest=?,channel_id=?,message_id=? WHERE id=? AND cycle=?",
                       (incident["digest"], str(channel), str(message), incident["id"], incident["cycle"]))

    def attach_agent(self, ident, cycle, thread_id, job_id):
        with self.store.db() as db:
            db.execute("UPDATE production_incidents SET thread_id=?,job_id=? WHERE id=? AND cycle=?", (str(thread_id), job_id, ident, cycle))

    def attach_thread(self, ident, cycle, thread_id):
        with self.store.db() as db:
            db.execute('UPDATE production_incidents SET thread_id=? WHERE id=? AND cycle=?', (str(thread_id), ident, cycle))

    def proposal(self, ident):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM production_proposals WHERE id=?", (ident,)).fetchone()
            if not row:
                raise ValueError("proposal unavailable")
            return dict(row, payload=json.loads(row["payload"]))

    def owner_action(self, event_id, user_id, action, target):
        with self.store.db() as db:
            cursor = db.execute("INSERT OR IGNORE INTO production_actions VALUES(?,?,?,?,?)",
                                (str(event_id), str(user_id), action, target, time.time()))
            return bool(cursor.rowcount)


def start_receiver(incidents, token, port=8788, host="0.0.0.0"):
    if not isinstance(token, str) or len(token) < 32:
        raise ValueError("dedicated relay credential missing")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, *_):
            pass  # Never log headers, bodies or credentials.

        def answer(self, status):
            body = json.dumps(dict(accepted=status == 200)).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/metrics":
                self.answer(404)
                return
            try:
                body = incidents.metrics().encode()
            except Exception:
                self.answer(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()):
                self.answer(401)
                return
            route = self.path.removeprefix("/alertmanager/")
            if not self.path.startswith("/alertmanager/") or route not in ROUTES:
                self.answer(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BODY:
                    self.answer(413)
                    return
                data = self.rfile.read(length)
                if len(data) != length:
                    raise ValueError("incomplete request")
                payload = json.loads(data)
                if not isinstance(payload, dict):
                    raise ValueError("invalid payload")
                incidents.accept(route, payload)
            except (ValueError, KeyError, TypeError, AttributeError):
                self.answer(400)
                return
            except Exception:
                self.answer(503)
                return
            self.answer(200)  # Durable SQLite commit precedes acknowledgement.

    server = ThreadingHTTPServer((host, port), Handler)
    thread = threading.Thread(target=server.serve_forever, name="labops-alert-intake", daemon=True)
    thread.start()
    return server
