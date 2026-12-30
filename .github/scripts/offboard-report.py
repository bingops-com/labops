#!/usr/bin/env python3
"""Read-only LabOps pilot. Project approved YAML, then run only analyze/plan."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
from pathlib import Path

import yaml

MAX_FILE = 2 * 1024 * 1024
DENIED = ("secret", "credential", "tfstate", "tfvars", "kubeconfig", "talosconfig", ".env", ".key", ".pem", "sops")
REFERENCE_OBJECTS = {"secretKeyRef", "secretRef", "configMapKeyRef", "configMapRef", "configMap", "secret", "persistentVolumeClaim", "cluster", "scaleTargetRef", "service", "roleRef", "nodePublishSecretRef"}
REFERENCE_SCALARS = {"secretName", "serviceAccountName", "volumeName"}
DROP = {"data", "stringData", "binaryData", "encryptedData", "command", "args", "annotations", "managedFields"}


class BoundaryError(Exception):
    """An input or tool boundary was violated; never include source values."""


class Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            name = self.construct_object(key, deep=False)
            if not isinstance(name, str) or name in keys:
                raise BoundaryError("YAML requires unique string keys")
            keys.add(name)
        return super().construct_mapping(node, deep=deep)


def approved(root: Path, relative: str) -> Path:
    path = Path(relative)
    if sensitive(relative) or path.is_absolute() or ".." in path.parts or not relative or any(ord(c) < 33 or c in '\\"' for c in relative):
        raise BoundaryError("Invalid approved input path")
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise BoundaryError("Symlink inputs are forbidden")
    if not current.is_file() or current.stat().st_size > MAX_FILE:
        raise BoundaryError("Approved input is unavailable or exceeds its budget")
    return current


def sensitive(path: str) -> bool:
    return any(token in path.lower() for token in DENIED)


def documents(path: Path):
    try:
        text = path.read_text()
        if any(isinstance(token, yaml.tokens.AliasToken) for token in yaml.scan(text)):
            raise BoundaryError("YAML aliases require separate review")
        loader = Loader(text)
        try:
            count = 0
            while loader.check_data():
                count += 1
                if count > 1000:
                    raise BoundaryError("Approved YAML document budget exceeded")
                node = loader.get_node()
                document = loader.construct_document(node)
                if document is None:
                    continue
                if not isinstance(document, dict):
                    raise BoundaryError("Approved YAML document must be a mapping")
                yield document, node.start_mark.line + 1
        finally:
            loader.dispose()
    except (yaml.YAMLError, UnicodeError, OSError, RecursionError):
        raise BoundaryError("Invalid approved YAML input; source details suppressed") from None


def identifiers(value):
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items() if isinstance(key, str) and isinstance(item, str)}


def project(value, depth=0):
    """Keep reference structure, not scalar configuration, commands or values."""
    if depth > 64:
        raise BoundaryError("Approved YAML nesting budget exceeded")
    if isinstance(value, list):
        return [item for entry in value if (item := project(entry, depth + 1))]
    if not isinstance(value, dict):
        return None
    result = {}
    for key, item in value.items():
        if key in DROP:
            continue
        if key == "metadata":
            meta = {k: v for k, v in item.items() if k in {"name", "namespace"} and isinstance(v, str)} if isinstance(item, dict) else {}
            if isinstance(item, dict):
                if item.get("labels"):
                    meta["labels"] = identifiers(item["labels"])
                if item.get("finalizers"):
                    meta["finalizers"] = [x for x in item["finalizers"] if isinstance(x, str)]
                if item.get("ownerReferences"):
                    meta["ownerReferences"] = [{k: v for k, v in owner.items() if k in {"name", "kind", "apiVersion"} and isinstance(v, str)} for owner in item["ownerReferences"] if isinstance(owner, dict)]
                if isinstance(item.get("annotations"), dict) and str(item["annotations"].get("offboard.dev/protect", "")).lower() == "true":
                    meta["annotations"] = {"offboard.dev/protect": "true"}
            result[key] = meta
        elif key in REFERENCE_OBJECTS:
            result[key] = {k: v for k, v in item.items() if k in {"name", "namespace", "kind", "apiVersion", "apiGroup", "group", "claimName"} and isinstance(v, str)} if isinstance(item, dict) else {}
        elif key in REFERENCE_SCALARS and isinstance(item, str):
            result[key] = item
        elif key in {"selector", "podSelector"}:
            if isinstance(item, dict):
                result[key] = {"matchLabels": identifiers(item["matchLabels"])} if "matchLabels" in item else identifiers(item)
                if "matchExpressions" in item:
                    result[key]["matchExpressions"] = []
            else:
                result[key] = "unsupported-selector"
        elif key in {"imagePullSecrets", "subjects"} and isinstance(item, list):
            result[key] = [{k: v for k, v in entry.items() if k in {"name", "namespace", "kind"} and isinstance(v, str)} for entry in item if isinstance(entry, dict)]
        elif key == "env" and isinstance(item, list):
            result[key] = []
            for entry in item:
                if not isinstance(entry, dict):
                    continue
                env = {"value": "[redacted]"} if "value" in entry else {}
                if "valueFrom" in entry:
                    env["valueFrom"] = project(entry["valueFrom"], depth + 1)
                if env:
                    result[key].append(env)
        elif key == "hostPath":
            result[key] = {}
        elif isinstance(item, (dict, list)):
            child = project(item, depth + 1)
            if child:
                result[key] = child
    return result


def manifest(document):
    kind = document.get("kind", "")
    result = {k: document[k] for k in ("apiVersion", "kind") if isinstance(document.get(k), str)}
    result.update(project({"metadata": document.get("metadata", {})}))
    if "secret" in str(kind).lower():
        return result
    if kind == "Kustomization":
        for key, value in document.items():
            if key not in {"apiVersion", "kind"}:
                if key in {"resources", "bases"}:
                    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                        raise BoundaryError("Invalid approved Kustomize reference list")
                    if any(urlsplit(item).username is not None for item in value):
                        raise BoundaryError("Embedded reference credentials are forbidden")
                result[key] = value if key in {"resources", "bases", "namespace"} else {}
        return result
    if kind == "Application":
        spec = document.get("spec", {})
        source = spec.get("source", {})
        for url in (source.get("repoURL", ""), spec.get("destination", {}).get("server", "")):
            if isinstance(url, str) and urlsplit(url).username is not None:
                raise BoundaryError("Embedded URL credentials are forbidden")
        result["spec"] = {"source": {k: v for k, v in source.items() if k in {"path", "repoURL", "targetRevision"} and isinstance(v, str)}, "destination": identifiers(spec.get("destination", {}))}
        for key in ("helm", "kustomize", "directory", "plugin"):
            if key in source:
                result["spec"]["source"][key] = {}
        if "sources" in spec:
            result["spec"]["sources"] = []
        return result
    result.update(project({k: v for k, v in document.items() if k not in {"apiVersion", "kind", "metadata"}}))
    return result


def snapshot(repo: Path, destination: Path):
    scope = json.loads(approved(repo, ".github/offboard/scope.json").read_text())
    inventory_text = approved(repo, ".github/offboard/inventory.yaml").read_text()
    inventory = next(documents(approved(repo, ".github/offboard/inventory.yaml")))[0]
    if not scope["applications"] or not all(isinstance(app, str) and re.fullmatch(r"[a-z][a-z0-9.-]{0,99}", app) for app in scope["applications"]) or set(scope["applications"]) != set(inventory["applications"]):
        raise BoundaryError("Scope and inventory applications disagree")
    (destination / ".offboard.yaml").write_text(inventory_text)
    if any(not isinstance(path, str) or not path.startswith("apps/") for path in [*scope["files"], *scope["directories"]]):
        raise BoundaryError("The pilot only approves first-party apps paths")
    paths = set(scope["files"])
    for directory in scope["directories"]:
        checked = approved(repo, directory + "/kustomization.yaml")
        for path in checked.parent.iterdir():
            if path.suffix in {".yaml", ".yml", ".json"} and not path.is_dir():
                paths.add(path.relative_to(repo).as_posix())
    line_map, excluded = {}, []
    for relative in sorted(paths):
        if sensitive(relative) or Path(relative).name in {"values.yaml", "values.yml", "release.json"} or ".patch." in relative:
            excluded.append(relative)
            continue
        output, mapping = "", {}
        for document, original_line in documents(approved(repo, relative)):
            if output:
                output += "---\n"
            mapping[output.count("\n") + 1] = original_line
            output += yaml.safe_dump(manifest(document), sort_keys=False)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(output)
        line_map[relative] = mapping
    for external in inventory.get("external", []):
        relative = external["source"]
        if sensitive(relative):
            raise BoundaryError("External declaration points at a denied input")
        approved(repo, relative)  # Existence only; do not read Terraform/DNS values.
        target = destination / relative
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("# Declared external source exists; contents were not read.\n")
    return scope, line_map, excluded


def build_tool(repo: Path, directory: Path, allow_downloads=False) -> tuple[Path, dict]:
    metadata = json.loads(approved(repo, ".github/offboard/source.json").read_text())
    if not re.fullmatch(r"[a-zA-Z0-9.+-]{1,60}", metadata["version"]) or not re.fullmatch(r"[a-f0-9]{40}", metadata["revision"]):
        raise BoundaryError("Invalid pinned tool version or revision")
    archive_path = approved(repo, ".github/offboard/" + metadata["archive"])
    if hashlib.sha256(archive_path.read_bytes()).hexdigest() != metadata["sha256"]:
        raise BoundaryError("Pinned Offboard archive checksum mismatch")
    source = directory / "tool-source"
    source.mkdir()
    with tarfile.open(archive_path, "r:gz") as archive:
        members = archive.getmembers()
        if sorted(m.name for m in members if m.isfile()) != sorted(metadata["files"]):
            raise BoundaryError("Offboard archive file allowlist mismatch")
        for member in members:
            if member.isdir():
                if Path(member.name).is_absolute() or ".." in Path(member.name).parts:
                    raise BoundaryError("Offboard archive directory escapes extraction boundary")
                continue
            if not member.isfile() or member.size > MAX_FILE:
                raise BoundaryError("Offboard archive contains an unsafe entry")
            path = Path(member.name)
            if path.is_absolute() or ".." in path.parts:
                raise BoundaryError("Offboard archive escapes extraction boundary")
            content = archive.extractfile(member).read()
            if hashlib.sha256(content).hexdigest() != metadata["files"][member.name]:
                raise BoundaryError("Offboard source file checksum mismatch")
            target = source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    binary = directory / "offboard"
    # No user Go config, toolexec, C compiler or private module credentials.
    env = {key: os.environ[key] for key in ("PATH", "HOME", "GOROOT", "GOCACHE", "GOMODCACHE") if key in os.environ}
    env.update(GOENV="off", GOTOOLCHAIN="local", GOFLAGS="", CGO_ENABLED="0", GOPROXY="https://proxy.golang.org" if allow_downloads else "off", GOSUMDB="sum.golang.org" if allow_downloads else "off")
    result = subprocess.run(["go", "build", "-mod=readonly", "-trimpath", "-buildvcs=false", "-ldflags", "-X main.version=" + metadata["version"], "-o", str(binary), "./cmd/offboard"], cwd=source, env=env, capture_output=True, timeout=180)
    if result.returncode or not binary.is_file():
        raise BoundaryError("Offboard build failed; use a working Go 1.26+ toolchain and the pinned module dependencies")
    return binary, metadata


def source_citations(report, line_map):
    def source(item):
        if item["path"] == ".offboard.yaml":
            item["path"] = ".github/offboard/inventory.yaml"
        elif item["path"] in line_map:
            item["line"] = line_map[item["path"]].get(item["line"], item["line"])
    for resource in report["resources"]:
        if resource["status"] not in {"KEEP", "REVIEW", "BLOCKED", "REMOVE CANDIDATE"}:
            raise BoundaryError("Unknown classifier status requires a reviewed integration update")
        for item in resource["sources"]:
            source(item)
        if resource["status"] == "REMOVE CANDIDATE":
            resource["status"] = "REVIEW"
        resource["evidence"].append("Read-only reference projection; retirement requires a separately reviewed complete input set.")
    for edge in report["edges"]:
        source(edge["source"])


def write_report(output: Path, name: str, content: str):
    with tempfile.NamedTemporaryFile(mode="w", dir=output, delete=False) as file:
        file.write(content)
        temporary = Path(file.name)
    temporary.replace(output / name)


def run(repo: Path, output: Path, app: str, allow_downloads=False):
    if output.is_symlink() or output == repo or (output.is_relative_to(repo) and not output.is_relative_to(repo / ".runtime/offboard")):
        raise BoundaryError("Reports must use .runtime/offboard or an external output directory")
    if any(parent.is_symlink() for parent in (output, *output.parents)):
        raise BoundaryError("Output symlink paths are forbidden")
    with tempfile.TemporaryDirectory(prefix="labops-offboard-") as temporary:
        temporary = Path(temporary)
        inputs = temporary / "approved-inputs"
        inputs.mkdir()
        scope, line_map, excluded = snapshot(repo, inputs)
        if app != "all" and app not in scope["applications"]:
            raise BoundaryError("Application is outside the approved pilot scope")
        binary, metadata = build_tool(repo, temporary, allow_downloads)
        output.mkdir(parents=True, exist_ok=True, mode=0o700)
        summary = ["# Offboard — LabOps read-only pilot", "", "Metadata/reference projection only. No retirement authorization, AI, live access or proposal publication.", "", "| Application | Command | KEEP | REVIEW | BLOCKED |", "| --- | --- | --- | --- | --- |"]
        for selected in scope["applications"] if app == "all" else [app]:
            for command in ("analyze", "plan"):
                # No GH/model token, kubeconfig, Terraform credentials or agent options.
                result = subprocess.run([str(binary), command, selected, "--repo", str(inputs), "--format", "json"], env={"PATH": os.defpath, "HOME": str(temporary), "LANG": "C.UTF-8"}, capture_output=True, timeout=60)
                if result.returncode:
                    raise BoundaryError("Deterministic analysis failed; raw input and process diagnostics suppressed")
                report = json.loads(result.stdout)
                source_citations(report, line_map)
                for kind, group, name in [("Cluster", "postgresql.cnpg.io", "arcade-postgresql"), ("ScheduledBackup", "postgresql.cnpg.io", "arcade-postgresql-daily"), ("ObjectStore", "barmancloud.cnpg.io", "arcade-postgresql")]:
                    matches = [r for r in report["resources"] if r["kind"] == kind and r.get("group", "") == group and r["name"] == name and r.get("namespace") == "games"]
                    if len(matches) != 1 or matches[0]["status"] != "KEEP":
                        raise BoundaryError("Shared Arcade inventory is stale or no longer protected; review owning manifests")
                counts = {status: sum(r["status"] == status for r in report["resources"]) for status in ("KEEP", "REVIEW", "BLOCKED")}
                summary.append(f"| {selected} | {command} | {counts['KEEP']} | {counts['REVIEW']} | {counts['BLOCKED']} |")
                report["labops_integration"] = {"mode": "read-only", "environment": "labprod", "proposals_enabled": False, "agent_enabled": False, "projection": "metadata and references only", "tool_revision": metadata["revision"], "tool_version": metadata["version"], "limitations": scope["limitations"], "excluded_paths": excluded}
                write_report(output, selected + "." + command + ".json", json.dumps(report, indent=2) + "\n")
        write_report(output, "summary.md", "\n".join(summary) + "\n\nLimitations:\n\n" + "\n".join("- " + x for x in scope["limitations"]) + "\n")
    print("Offboard read-only pilot: reports generated; no retirement proposal or infrastructure operation.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path)
    parser.add_argument("--app", default="all")
    parser.add_argument("--allow-module-downloads", action="store_true", help="Permit public Go module downloads during the pinned build; analysis remains offline")
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output or repo / ".runtime/offboard"
    try:
        run(repo, output.absolute(), args.app, args.allow_module_downloads)
    except BoundaryError as error:
        print("Offboard pilot: " + str(error), file=sys.stderr)
        return 1
    except (KeyError, TypeError, AttributeError, RecursionError, ValueError, OSError, subprocess.SubprocessError):
        print("Offboard pilot failed: check approved inputs, checksums and toolchain; sensitive diagnostics suppressed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
