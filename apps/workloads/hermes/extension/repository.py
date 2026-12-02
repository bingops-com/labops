"""Bounded read-only LabOps context for operational incident repair."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import urllib.error
import urllib.request
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode


REPO = "bingops-com/labops"
API = "https://api.github.com/repos/" + REPO


def allowed_path(path):
    if not isinstance(path, str) or str(PurePosixPath(path)) != path or ".." in PurePosixPath(path).parts:
        return False
    if any(ord(c) < 33 or c in "\\?#%" for c in path):
        return False
    if not path.startswith(("apps/", "docs/")) or not path.endswith((".yaml", ".yml", ".md")):
        return False
    return not path.endswith("AGENTS.md") and not any(word in path.lower() for word in ("secret", "token", "credential", "kubeconfig", "talosconfig", "/charts/"))


def readable_path(path):
    # Repository instructions are available to the agent, but never editable.
    return path == "AGENTS.md" or allowed_path(path) or (
        isinstance(path, str) and path.startswith("apps/") and path.endswith("/AGENTS.md") and
        str(PurePosixPath(path)) == path and ".." not in PurePosixPath(path).parts and
        not any(ord(c) < 33 or c in "\\?#%" for c in path))


class Repository:
    def request(self, method, path, payload=None):
        headers = {"User-Agent": "Hubertnetes-LabOps/1.0", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if method != "GET" or payload is not None:
            raise PermissionError("repository context is read-only")
        body = None
        req = urllib.request.Request(API + path, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as response:
                raw = response.read(2*1024*1024 + 1)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise RuntimeError(f"GitHub request failed ({error.code}); response suppressed") from None
        if len(raw) > 2*1024*1024:
            raise ValueError("repository response too large")
        return json.loads(raw)

    def base(self, revision=None):
        if revision is not None and not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("use a full immutable commit SHA")
        data = self.request("GET", "/commits/" + (revision or "master"))
        if not data:
            raise ValueError("repository revision unavailable")
        return data

    def read(self, path, revision):
        if not readable_path(path) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError("path/revision outside the review scope")
        data = self.request("GET", "/contents/" + quote(path, safe="/") + "?" + urlencode(dict(ref=revision)))
        if not data or data.get("type") != "file" or data.get("size", 0) > 65536:
            raise ValueError("expected an existing text file below 64 KiB")
        content = base64.b64decode(data["content"]).decode()
        return dict(path=path, base_sha=revision, sha256=hashlib.sha256(content.encode()).hexdigest(), content=content)

    def inspect(self, params):
        revision = self.base(params.get("base_sha"))["sha"]
        if params["operation"] == "read":
            return self.read(params["path"], revision)
        if params["operation"] != "list":
            raise ValueError("unknown repository operation")
        tree = self.request("GET", f"/git/trees/{revision}?recursive=1")
        paths = [item["path"] for item in tree["tree"] if item["type"] == "blob" and readable_path(item["path"])]
        return dict(base_sha=revision, paths=paths[:1800], truncated=bool(tree.get("truncated")) or len(paths)>1800)
