"""Private image uploads, expiring bearer reads. Python standard library only."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import struct
import threading
import time
import urllib.parse
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_UPLOAD = 25 * 1024 * 1024
MAX_STORAGE = 1024 * 1024 * 1024
MAX_FILES = 200
MAX_PIXELS = 32_000_000
TTLS = {3600, 86400, 604800}
TYPES = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
PUBLIC = re.compile(r"/i/([A-Za-z0-9_-]{43})\.(png|jpg|webp)")
ITEM = re.compile(r"/api/uploads/([0-9a-f]{32})(/link)?")


class Rejected(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def require(condition, status, message):
    if not condition:
        raise Rejected(status, message)


def image_info(data):
    """Validate raster framing and bounded dimensions without executing decoders.

    Original bytes are retained. This is format/framing validation, not a full
    pixel decode or malware scan. SVG, HTML, animation and external URLs fail.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        pos, width, height, ended, first, pixels = 8, 0, 0, False, True, False
        while pos + 12 <= len(data):
            size = int.from_bytes(data[pos:pos + 4], "big")
            kind = data[pos + 4:pos + 8]
            require(pos + size + 12 <= len(data), 415, "PNG incomplet.")
            payload = data[pos + 8:pos + 8 + size]
            crc = int.from_bytes(data[pos + 8 + size:pos + 12 + size], "big")
            require(zlib.crc32(kind + payload) & 0xFFFFFFFF == crc, 415, "PNG invalide.")
            if first:
                require(kind == b"IHDR" and size == 13, 415, "PNG invalide.")
                width, height = struct.unpack(">II", payload[:8])
                first = False
            if kind == b"IDAT":
                pixels = True
            require(kind != b"acTL", 415, "Images animées non prises en charge.")
            pos += size + 12
            if kind == b"IEND":
                require(size == 0 and pos == len(data), 415, "PNG invalide.")
                ended = True
                break
        require(ended and pixels, 415, "PNG incomplet.")
        ext = "png"
    elif data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
        pos, width, height = 2, 0, 0
        while pos < len(data) - 2:
            require(data[pos] == 255, 415, "JPEG invalide.")
            while pos < len(data) and data[pos] == 255:
                pos += 1
            require(pos < len(data), 415, "JPEG incomplet.")
            marker = data[pos]
            pos += 1
            if marker == 0xDA:
                break
            require(marker not in (0xD8, 0xD9, 0), 415, "JPEG invalide.")
            require(pos + 2 <= len(data), 415, "JPEG incomplet.")
            size = int.from_bytes(data[pos:pos + 2], "big")
            require(size >= 2 and pos + size <= len(data), 415, "JPEG incomplet.")
            if marker in (0xC0, 0xC1, 0xC2):
                require(size >= 8, 415, "JPEG invalide.")
                height, width = struct.unpack(">HH", data[pos + 3:pos + 7])
            pos += size
        ext = "jpg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        require(int.from_bytes(data[4:8], "little") + 8 == len(data), 415, "WebP incomplet.")
        kind = data[12:16]
        if kind == b"VP8X":
            require(not data[20] & 2, 415, "Images animées non prises en charge.")
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
        elif kind == b"VP8L" and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], "little")
            width, height = 1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF)
        elif kind == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            width = int.from_bytes(data[26:28], "little") & 0x3FFF
            height = int.from_bytes(data[28:30], "little") & 0x3FFF
        else:
            raise Rejected(415, "WebP invalide.")
        ext = "webp"
    else:
        raise Rejected(415, "Formats acceptés : PNG, JPEG, WebP statiques.")
    require(width > 0 and height > 0 and width * height <= MAX_PIXELS, 413, "Image limitée à 32 mégapixels.")
    return ext, width, height


class Store:
    def __init__(self, directory, origin, owner="bingops", clock=time.time):
        self.directory, self.origin, self.owner, self.clock = Path(directory), origin.rstrip("/"), owner, clock
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.directory / "index.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS uploads (id TEXT PRIMARY KEY, name TEXT NOT NULL, ext TEXT NOT NULL, size INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL)")
        self.db.commit()
        self.cleanup()

    def cleanup(self):
        with self.lock:
            expired = self.db.execute("SELECT id,ext FROM uploads WHERE expires<=?", (int(self.clock()),)).fetchall()
            for row in expired:
                (self.directory / (row["id"] + "." + row["ext"])).unlink(missing_ok=True)
            self.db.execute("DELETE FROM uploads WHERE expires<=?", (int(self.clock()),))
            self.db.commit()
            # Recover files from a crash between atomic file persistence and commit.
            known = {row[0] for row in self.db.execute("SELECT id FROM uploads")}
            for path in self.directory.iterdir():
                if re.fullmatch(r"[0-9a-f]{32}\.(png|jpg|webp|part)", path.name) and path.stem not in known:
                    path.unlink(missing_ok=True)

    def metadata(self, row):
        return {key: row[key] for key in ("id", "name", "ext", "size", "width", "height", "created", "expires")}

    def list(self):
        self.cleanup()
        with self.lock:
            return [self.metadata(row) for row in self.db.execute("SELECT * FROM uploads ORDER BY created DESC,id")]

    def upload(self, data, name, ttl):
        require(ttl in TTLS, 400, "Durée invalide.")
        ext, width, height = image_info(data)
        self.cleanup()
        with self.lock:
            count, used = self.db.execute("SELECT count(*),coalesce(sum(size),0) FROM uploads").fetchone()
            require(count < MAX_FILES and used + len(data) <= MAX_STORAGE, 507, "Quota de stockage atteint.")
            now, identifier, token = int(self.clock()), uuid.uuid4().hex, secrets.token_urlsafe(32)
            name = Path(name.replace("\\", "/")).name[:120] or "image." + ext
            name = "".join(c for c in name if ord(c) >= 32 and ord(c) != 127)
            path = self.directory / (identifier + "." + ext)
            temporary = path.with_suffix(".part")
            try:
                with temporary.open("xb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                temporary.replace(path)
                self.db.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?,?,?,?)", (identifier, name, ext, len(data), width, height, now, now + ttl, hashlib.sha256(token.encode()).hexdigest()))
                self.db.commit()
            except BaseException:
                self.db.rollback()
                path.unlink(missing_ok=True)
                temporary.unlink(missing_ok=True)
                raise
            row = self.db.execute("SELECT * FROM uploads WHERE id=?", (identifier,)).fetchone()
            return {**self.metadata(row), "url": self.origin + "/i/" + token + "." + ext}

    def renew(self, identifier, ttl):
        require(ttl in TTLS, 400, "Durée invalide.")
        with self.lock:
            row = self.db.execute("SELECT * FROM uploads WHERE id=? AND expires>?", (identifier, int(self.clock()))).fetchone()
            require(row is not None, 404, "Image introuvable.")
            token = secrets.token_urlsafe(32)
            expires = int(self.clock()) + ttl
            self.db.execute("UPDATE uploads SET token_hash=?,expires=? WHERE id=?", (hashlib.sha256(token.encode()).hexdigest(), expires, identifier))
            self.db.commit()
            return {"url": self.origin + "/i/" + token + "." + row["ext"], "expires": expires}

    def remove(self, identifier):
        with self.lock:
            row = self.db.execute("SELECT id,ext FROM uploads WHERE id=?", (identifier,)).fetchone()
            if row:
                (self.directory / (row["id"] + "." + row["ext"])).unlink(missing_ok=True)
                self.db.execute("DELETE FROM uploads WHERE id=?", (identifier,))
                self.db.commit()

    def read(self, token, ext):
        with self.lock:
            row = self.db.execute("SELECT * FROM uploads WHERE token_hash=? AND ext=? AND expires>?", (hashlib.sha256(token.encode()).hexdigest(), ext, int(self.clock()))).fetchone()
            require(row is not None, 404, "Lien invalide ou expiré.")
            try:
                return (self.directory / (row["id"] + "." + ext)).read_bytes(), TYPES[ext]
            except FileNotFoundError:
                raise Rejected(404, "Image introuvable.") from None


class Handler(BaseHTTPRequestHandler):
    server_version = "LabOps Images"

    def log_message(self, *_):
        pass  # Bearer links, filenames and session headers never enter logs.

    def send(self, status, payload, content_type="application/json; charset=utf-8"):
        if isinstance(payload, dict):
            payload = json.dumps(payload, ensure_ascii=False).encode()
        if isinstance(payload, str):
            payload = payload.encode()
        self.send_response(status)
        for key, value in {"Content-Type": content_type, "Content-Length": str(len(payload)), "Cache-Control": "no-store, private, max-age=0", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; object-src 'none'"}.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def dispatch(self):
        store = self.server.store
        path = urllib.parse.urlsplit(self.path).path
        if path == "/healthz" and self.command in ("GET", "HEAD"):
            with store.lock:
                store.db.execute("SELECT 1").fetchone()
            self.send(200, {"ok": True})
            return
        public = PUBLIC.fullmatch(path)
        if public and self.command in ("GET", "HEAD"):
            data, kind = store.read(*public.groups())
            self.send(200, data, kind)
            return
        require(self.headers.get("X-Authentik-Username") == store.owner, 403, "Authentification requise.")
        if self.command not in ("GET", "HEAD"):
            require(self.headers.get("Origin") == store.origin, 403, "Origine refusée.")
            require(not self.headers.get("Transfer-Encoding"), 400, "Transfert non pris en charge.")
        if path == "/api/uploads" and self.command == "GET":
            self.send(200, {"uploads": store.list(), "maxUpload": MAX_UPLOAD, "maxStorage": MAX_STORAGE})
            return
        if path == "/api/uploads" and self.command == "POST":
            require(self.headers.get("Content-Type", "").split(";")[0] in (*TYPES.values(), "application/octet-stream"), 415, "Format non pris en charge.")
            length = int(self.headers.get("Content-Length", "0"))
            require(0 < length <= MAX_UPLOAD, 413, "Fichier limité à 25 Mio.")
            self.connection.settimeout(30)
            data = self.rfile.read(length)
            require(len(data) == length, 400, "Envoi incomplet.")
            ttl = int(self.headers.get("X-Link-TTL", "86400"))
            name = urllib.parse.unquote(self.headers.get("X-File-Name", "image"))
            self.send(201, store.upload(data, name, ttl))
            return
        item = ITEM.fullmatch(path)
        if item and self.command == "DELETE" and not item[2]:
            store.remove(item[1])
            self.send(200, {"ok": True})
            return
        if item and self.command == "POST" and item[2] == "/link":
            length = int(self.headers.get("Content-Length", "0"))
            require(0 < length <= 128 and self.headers.get("Content-Type") == "application/json", 400, "Requête invalide.")
            body = json.loads(self.rfile.read(length))
            require(isinstance(body, dict), 400, "Requête invalide.")
            self.send(200, store.renew(item[1], body.get("ttl", 86400)))
            return
        assets = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8")}
        require(path in assets and self.command in ("GET", "HEAD"), 404, "Page introuvable.")
        filename, kind = assets[path]
        self.send(200, (Path(__file__).parent / filename).read_bytes(), kind)

    def handle_request(self):
        try:
            self.dispatch()
        except Rejected as error:
            self.send(error.status, {"error": error.message})
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            self.send(400, {"error": "Requête invalide."})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        except Exception:
            self.send(500, {"error": "Service indisponible."})

    do_GET = do_HEAD = do_POST = do_DELETE = do_PUT = do_OPTIONS = handle_request


class Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    request_queue_size = 16

    def __init__(self, address, store):
        self.store = store
        self.slots = threading.BoundedSemaphore(4)
        super().__init__(address, Handler)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(30)
        return sock, address

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def main():
    os.umask(0o077)
    store = Store(os.environ.get("DATA_DIR", "/data"), os.environ.get("PUBLIC_ORIGIN", "https://images.lab.bingo"))
    server = Server(("127.0.0.1", 3000), store)
    def clean():
        while True:
            time.sleep(300)
            store.cleanup()
    threading.Thread(target=clean, daemon=True).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
