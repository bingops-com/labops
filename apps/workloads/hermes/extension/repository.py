"""Bounded LabOps reads and owner-requested draft PRs; no merge or cluster writes."""
from __future__ import annotations

import base64
import difflib
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode

from .core import parse_yaml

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
        token = os.environ.get("LABOPS_GITHUB_TOKEN", "").strip()
        if token:
            headers["Authorization"] = "Bearer " + token
        if method != "GET" and not token:
            raise PermissionError("dedicated GitHub credential is not configured")
        body = json.dumps(payload).encode() if payload is not None else None
        if body:
            headers["Content-Type"] = "application/json"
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


def propose(incidents, repository, params):
    incident = incidents.get(params["incident_id"])
    if incident["cycle"] != params["cycle"] or incident["payload"]["status"] != "firing":
        raise ValueError("incident episode is no longer active")
    if not 1 <= len(params["edits"]) <= 5 or len(params["title"]) > 120 or len(params["summary"]) > 2000:
        raise ValueError("proposal exceeds review limits")
    revision = repository.base(params["base_sha"])["sha"]
    seen, patch = set(), []
    for edit in params["edits"]:
        path, content = edit["path"], edit["content"]
        if not allowed_path(path) or path in seen or not isinstance(content, str) or len(content.encode()) > 65536:
            raise ValueError("duplicate or oversized proposal file")
        before = repository.read(path, revision)
        if before["sha256"] != edit["expected_sha256"] or before["content"] == content:
            raise ValueError("stale or unchanged proposal")
        if re.search(r"-----BEGIN .*PRIVATE KEY|\b(?:gh[pousr]_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+)\b", content):
            raise ValueError("credential-like material forbidden")
        if path.endswith((".yaml", ".yml")):
            # Validate ordinary GitOps YAML. Multi-document manifests are handled
            # by the same safe parser used by Hermes, never an executable loader.
            for document in re.split(r"(?m)^---\s*$", content):
                parsed = parse_yaml(document)
                if isinstance(parsed, dict) and parsed.get("kind") == "Secret" and (parsed.get("data") or parsed.get("stringData")):
                    raise ValueError("plaintext Secret forbidden")
        seen.add(path)
        patch.extend(difflib.unified_diff(before["content"].splitlines(True), content.splitlines(True), fromfile="a/"+path, tofile="b/"+path))
    diff = "".join(patch)
    if len(diff) > 30000:
        raise ValueError("patch exceeds review limit; propose a smaller correction")
    payload = dict(title=params["title"], summary=params["summary"], base_sha=revision, edits=params["edits"], diff=diff)
    ident = hashlib.sha256(json.dumps([incident["id"], incident["cycle"], payload], sort_keys=True).encode()).hexdigest()[:24]
    with incidents.store.db() as db:
        db.execute("INSERT OR IGNORE INTO production_proposals(id,incident_id,cycle,payload,created) VALUES(?,?,?,?,?)",
                   (ident, incident["id"], incident["cycle"], json.dumps(payload), time.time()))
    return dict(ok=True, proposal_id=ident, next_step="Owner reviews the diff in Discord and requests a draft PR. Nothing is applied.")


def create_draft_pr(repository, proposal):
    """Called exclusively by the exact owner's button handler, never an LLM tool."""
    if not os.environ.get("LABOPS_GITHUB_TOKEN", "").strip():
        raise PermissionError("dedicated GitHub credential is not configured")
    data = proposal["payload"]
    branch = "hermes/incident-" + proposal["id"]
    query = urlencode(dict(state="all", head="bingops-com:"+branch, base="master"))
    existing = repository.request("GET", "/pulls?"+query)
    if existing:
        return existing[0]["html_url"]
    head = repository.request("GET", "/git/ref/heads/" + branch)
    if head:
        for edit in data["edits"]:
            if repository.read(edit["path"], head["object"]["sha"])["content"] != edit["content"]:
                raise ValueError("existing branch differs from the reviewed proposal")
    else:
        commit = repository.base(data["base_sha"])
        entries = []
        for edit in data["edits"]:
            blob = repository.request("POST", "/git/blobs", dict(content=base64.b64encode(edit["content"].encode()).decode(), encoding="base64"))
            entries.append(dict(path=edit["path"], mode="100644", type="blob", sha=blob["sha"]))
        tree = repository.request("POST", "/git/trees", dict(base_tree=commit["commit"]["tree"]["sha"], tree=entries))
        new = repository.request("POST", "/git/commits", dict(message=data["title"], tree=tree["sha"], parents=[data["base_sha"]]))
        repository.request("POST", "/git/refs", dict(ref="refs/heads/"+branch, sha=new["sha"]))
    result = repository.request("POST", "/pulls", dict(title=data["title"], head=branch, base="master", draft=True,
        body=data["summary"]+"\n\nPrepared for owner review by Hubertnetes after an explicit incident action. No cluster command or merge was performed.\n\nValidation: proposal YAML syntax and exact base-file checks only; repository CI and human review remain required."))
    return result["html_url"]
