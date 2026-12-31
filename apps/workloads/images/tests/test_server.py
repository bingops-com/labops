import concurrent.futures
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zlib
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1] / "base"
spec = importlib.util.spec_from_file_location("images_server", BASE / "server.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


def png(width=2, height=2):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\0" + b"\x76\xb5\xa2" * width) if height != 2 else zlib.compress((b"\0" + b"\x76\xb5\xa2" * width) * height)) + chunk(b"IEND", b"")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.now = 1_000_000
        self.store = app.Store(self.temp.name, "https://images.example.invalid", clock=lambda: self.now)

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def upload(self, ttl=3600, name="reference.png"):
        return self.store.upload(png(), name, ttl)

    def token(self, value):
        return value["url"].rsplit("/", 1)[1].split(".")[0]

    def test_exact_original_bytes_and_private_metadata(self):
        item = self.upload()
        self.assertEqual(self.store.read(self.token(item), "png")[0], png())
        self.assertEqual((item["width"], item["height"]), (2, 2))
        self.assertNotIn("token_hash", self.store.list()[0])
        self.assertNotIn(self.token(item), json.dumps(dict(self.store.db.execute("SELECT * FROM uploads").fetchone())))
        self.assertNotIn("url", self.store.list()[0])

    def test_expiry_blocks_reads_before_cleanup_and_then_removes_file(self):
        item = self.upload()
        self.now += 3600
        with self.assertRaises(app.Rejected):
            self.store.read(self.token(item), "png")
        self.store.cleanup()
        self.assertEqual(self.store.list(), [])
        self.assertEqual(list(Path(self.temp.name).glob("*.png")), [])

    def test_renewal_revokes_old_link(self):
        item = self.upload()
        renewed = self.store.renew(item["id"], 86400)
        with self.assertRaises(app.Rejected):
            self.store.read(self.token(item), "png")
        self.assertEqual(self.store.read(self.token(renewed), "png")[0], png())
        self.assertEqual(renewed["expires"], self.now + 86400)

    def test_removed_image_and_wrong_extension_deny_reads(self):
        item = self.upload()
        with self.assertRaises(app.Rejected):
            self.store.read(self.token(item), "jpg")
        self.store.remove(item["id"])
        self.store.remove(item["id"])
        with self.assertRaises(app.Rejected):
            self.store.read(self.token(item), "png")

    def test_header_validation_size_and_format_rejection(self):
        for data in [b"<svg></svg>", b"<html>image</html>", b"GIF89a", b"", png()[:-1], png() + b"<html>"]:
            with self.subTest(data=data[:10]), self.assertRaises(app.Rejected):
                self.store.upload(data, "wrong.png", 3600)
        with self.assertRaises(app.Rejected):
            self.store.upload(png(100000, 100000), "huge.png", 3600)
        changed = bytearray(png());changed[20] ^= 1
        with self.assertRaises(app.Rejected):
            self.store.upload(changed, "bad-crc.png", 3600)
        with self.assertRaises(app.Rejected):
            self.upload(ttl=1)

    def test_storage_and_file_quotas_under_concurrent_uploads(self):
        with patch.object(app, "MAX_STORAGE", len(png()) * 2):
            def attempt(_):
                try:
                    self.upload()
                    return True
                except app.Rejected:
                    return False
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                self.assertEqual(sum(pool.map(attempt, range(8))), 2)
        with patch.object(app, "MAX_FILES", 2):
            with self.assertRaises(app.Rejected):
                self.upload()

    def test_restart_retains_index_and_removes_only_orphans(self):
        item = self.upload(name="../../reference.png")
        self.assertEqual(item["name"], "reference.png")
        orphan = Path(self.temp.name) / ("f" * 32 + ".part")
        orphan.write_bytes(b"orphan")
        self.store.db.close()
        self.store = app.Store(self.temp.name, "https://images.example.invalid", clock=lambda: self.now)
        self.assertFalse(orphan.exists())
        self.assertEqual(self.store.read(self.token(item), "png")[0], png())


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = app.Store(self.temp.name, "https://images.example.invalid")
        self.server = app.Server(("127.0.0.1", 0), self.store)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = "http://127.0.0.1:" + str(self.server.server_address[1])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.store.db.close()
        self.temp.cleanup()

    def call(self, path, method="GET", data=None, headers=None):
        req = urllib.request.Request(self.origin + path, data=data, method=method, headers=headers or {})
        try:
            response = urllib.request.urlopen(req)
        except urllib.error.HTTPError as error:
            response = error
        return response.status, response.read(), response.headers

    def test_anonymous_management_and_cross_origin_write_rejected(self):
        for path, method, data in [("/", "GET", None), ("/api/uploads", "GET", None), ("/api/uploads", "POST", png()), ("/api/uploads/" + "a" * 32, "DELETE", None)]:
            self.assertEqual(self.call(path, method, data)[0], 403)
        self.assertEqual(self.call("/api/uploads", "POST", png(), {"X-Authentik-Username": "bingops", "Origin": "https://wrong.example.invalid"})[0], 403)
        self.assertEqual(self.call("/api/uploads", "POST", png(), {"X-Authentik-Username": "other", "Origin": self.store.origin})[0], 403)

    def test_upload_and_cookie_free_direct_read_headers(self):
        headers = {"X-Authentik-Username": "bingops", "Origin": self.store.origin, "Content-Type": "image/png", "X-File-Name": "test.png"}
        status, body, _ = self.call("/api/uploads", "POST", png(), headers)
        self.assertEqual(status, 201)
        item = json.loads(body)
        path = item["url"].replace(self.store.origin, "")
        status, data, response = self.call(path)
        self.assertEqual((status, data), (200, png()))
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertIsNone(response["Set-Cookie"])
        self.assertEqual(self.call(path, "HEAD")[1], b"")
        self.assertEqual(self.call("/i/" + "a" * 43 + ".png")[0], 404)
        self.assertEqual(self.call("/healthz")[0], 200)
        self.assertEqual(self.call("/../../etc/passwd", headers={"X-Authentik-Username": "bingops"})[0], 404)

    def test_bad_json_and_oversized_upload(self):
        headers = {"X-Authentik-Username": "bingops", "Origin": self.store.origin, "Content-Type": "image/png"}
        with patch.object(app, "MAX_UPLOAD", 1):
            self.assertEqual(self.call("/api/uploads", "POST", png(), headers)[0], 413)
        item = self.store.upload(png(), "test.png", 3600)
        headers["Content-Type"] = "application/json"
        for data in (b"{broken", b"[]", b'{"ttl":true}', b'{"ttl":{}}'):
            self.assertEqual(self.call("/api/uploads/" + item["id"] + "/link", "POST", data, headers)[0], 400)


if __name__ == "__main__":
    unittest.main()
