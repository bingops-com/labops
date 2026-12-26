#!/usr/bin/env python3
"""Append a verified Astro build to the existing Caddy image using GHCR's API.

No Docker daemon or additional Python packages are needed. Publication uses the
operator's existing `gh` login; credentials stay in memory and are never logged.
"""

import argparse
import base64
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import urllib.error
import urllib.parse
import urllib.request

REPOSITORY = "bingops-com/blog"
REGISTRY = "https://ghcr.io"
# Public, deployed Caddy runtime. Retain this artifact for reproducible recovery.
BASE = "sha256:fe71fa3cd8bb2264d0c27590c98395a4f7bc21dd3a9eade28f5b0ff0b89724dc"
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


class Registry:
    def __init__(self, publish):
        headers = {}
        scope = "pull"
        if publish:
            user = command("gh", "api", "user", "--jq", ".login")
            token = command("gh", "auth", "token")
            basic = base64.b64encode(f"{user}:{token}".encode()).decode()
            headers["Authorization"] = "Basic " + basic
            scope += ",push"
        query = urllib.parse.urlencode({
            "service": "ghcr.io", "scope": f"repository:{REPOSITORY}:{scope}"
        })
        request = urllib.request.Request(f"{REGISTRY}/token?{query}", headers=headers)
        with urllib.request.urlopen(request, timeout=60) as response:
            self.token = json.load(response)["token"]

    def request(self, path, method="GET", data=None, content_type=None):
        url = path if path.startswith(REGISTRY + "/") else f"{REGISTRY}/v2/{REPOSITORY}/{path}"
        if not url.startswith(REGISTRY + "/"):
            raise ValueError("Unexpected registry upload destination")
        headers = {"Authorization": "Bearer " + self.token, "Accept": ACCEPT}
        if content_type:
            headers["Content-Type"] = content_type
        return urllib.request.urlopen(
            urllib.request.Request(url, data=data, method=method, headers=headers),
            timeout=120,
        )

    def read(self, path):
        with self.request(path) as response:
            return response.read()

    def blob(self, data):
        value = digest(data)
        try:
            with self.request("blobs/" + value, method="HEAD"):
                return value
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
        with self.request("blobs/uploads/", method="POST", data=b"") as response:
            location = response.headers["Location"]
        if location.startswith("/"):
            location = REGISTRY + location
        separator = "&" if "?" in location else "?"
        with self.request(
            location + separator + urllib.parse.urlencode({"digest": value}),
            method="PUT", data=data, content_type="application/octet-stream",
        ):
            return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Clean, built frontend checkout")
    parser.add_argument("--publish", action="store_true", help="Upload a source-specific tag to GHCR")
    args = parser.parse_args()
    source = args.source.resolve()
    if command("git", "-C", str(source), "status", "--porcelain"):
        raise ValueError("Frontend checkout must be clean before publication")
    revision = command("git", "-C", str(source), "rev-parse", "HEAD")
    epoch = int(command("git", "-C", str(source), "show", "-s", "--format=%ct", "HEAD"))
    dist = source / "dist"
    if not (dist / "index.html").is_file() or not (dist / "api/search.json").is_file():
        raise ValueError("Run npm ci && npm run build in the frontend checkout first")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        # Hide every old file below /app/dist, including removed routes/assets.
        whiteout = tarfile.TarInfo("app/dist/.wh..wh..opq")
        whiteout.mtime = epoch
        archive.addfile(whiteout)
        for path in [dist, *sorted(dist.rglob("*"))]:
            if path.is_symlink():
                raise ValueError("Static build must not contain symlinks")
            name = "app/dist" + ("/" + path.relative_to(dist).as_posix() if path != dist else "")
            info = archive.gettarinfo(str(path), arcname=name)
            info.uid = info.gid = 1337
            info.uname = info.gname = "blog"
            info.mode = 0o755 if path.is_dir() else 0o644
            info.mtime = epoch
            info.pax_headers = {}
            if path.is_file():
                with path.open("rb") as content:
                    archive.addfile(info, content)
            else:
                archive.addfile(info)
    raw_layer = buffer.getvalue()
    layer = gzip.compress(raw_layer, mtime=0)
    registry = Registry(args.publish)
    manifest = json.loads(registry.read("manifests/" + BASE))
    if "manifests" in manifest:
        platform = next(m for m in manifest["manifests"] if m.get("platform", {}) == {
            "architecture": "amd64", "os": "linux"
        })
        manifest = json.loads(registry.read("manifests/" + platform["digest"]))
    config_data = registry.read("blobs/" + manifest["config"]["digest"])
    assert digest(config_data) == manifest["config"]["digest"], "Base config digest mismatch"
    config = json.loads(config_data)
    assert config["architecture"] == "amd64" and config["os"] == "linux"
    config["created"] = datetime.fromtimestamp(epoch, timezone.utc).isoformat()
    config["rootfs"]["diff_ids"].append(digest(raw_layer))
    config.setdefault("history", []).append({
        "created": config["created"], "created_by": f"publish-static.py frontend {revision}"
    })
    config["config"].setdefault("Labels", {}).update({
        "org.opencontainers.image.source": "https://github.com/bingops-com/blog.bingops.com",
        "org.opencontainers.image.revision": revision,
        "org.opencontainers.image.base.digest": BASE,
    })
    new_config = encode(config)
    manifest["config"].update({"digest": digest(new_config), "size": len(new_config)})
    manifest["layers"].append({
        "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
        "digest": digest(layer), "size": len(layer),
    })
    new_manifest = encode(manifest)
    tag = "frontend-" + revision[:12]
    if args.publish:
        registry.blob(layer)
        registry.blob(new_config)
        with registry.request("manifests/" + tag, method="PUT", data=new_manifest,
                              content_type=manifest["mediaType"]) as response:
            assert response.headers["Docker-Content-Digest"] == digest(new_manifest)
        assert registry.read("manifests/" + tag) == new_manifest
    print(json.dumps({
        "published": args.publish, "repository": "ghcr.io/" + REPOSITORY,
        "tag": tag, "digest": digest(new_manifest), "frontend_revision": revision,
        "base_digest": BASE, "layer_bytes": len(layer),
    }))


if __name__ == "__main__":
    main()
