#!/usr/bin/env python3
"""Prepare non-secret Discord/Bitwarden configuration locally; never apply it."""
import argparse
import re
import uuid
import os
import tempfile
from pathlib import Path
import yaml

HERE = Path(__file__).resolve().parent
OVERLAY = HERE / "clusters/labprod"


class IndentedDumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def atomic_write(path, content):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".hermes-", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def configure(args, overlay=OVERLAY):
    for ident in (args.guild_id, args.owner_id):
        if not re.fullmatch(r"[0-9]{15,22}", ident):
            raise ValueError("Discord IDs must be 15–22 decimal digits")
    for ident in (args.discord_token_id, args.backup_password_id):
        uuid.UUID(ident)
    briefing_path = overlay / "briefings.yaml"
    config = yaml.safe_load(briefing_path.read_text())
    config["discord"].update(guild_id=args.guild_id, owner_id=args.owner_id)
    values_path = overlay / "values.yaml"
    values = yaml.safe_load(values_path.read_text())
    for env in values["extraEnv"]:
        if env["name"] == "DISCORD_ALLOWED_USERS":
            env["value"] = args.owner_id
    if args.model:
        if not re.fullmatch(r"[a-zA-Z0-9_.:/-]{1,100}", args.model):
            raise ValueError("invalid model id")
        values["config"]["model"]["default"] = args.model
    backup_path = overlay / "backup.yaml"
    backup = yaml.safe_load(backup_path.read_text())
    if args.activate:
        if not values["config"]["model"].get("default"):
            raise ValueError("choose an account-accessible Codex model before activation")
        values["replicaCount"] = 1
        backup["spec"]["suspend"] = False
    secrets = (overlay / "secrets.yaml.example").read_text().replace("CONFIGURE_DISCORD_TOKEN_UUID", args.discord_token_id).replace("CONFIGURE_BACKUP_PASSWORD_UUID", args.backup_password_id)
    kustom_path = overlay / "kustomization.yaml"
    kustomization = yaml.safe_load(kustom_path.read_text())
    for resource in ("bitwarden-token-sync.yaml", "secrets.yaml"):
        if resource not in kustomization["resources"]:
            kustomization["resources"].append(resource)
    for path, data in [(briefing_path, config), (values_path, values), (backup_path, backup), (kustom_path, kustomization)]:
        atomic_write(path, yaml.dump(data, Dumper=IndentedDumper, sort_keys=False, allow_unicode=True, explicit_start=True))
    atomic_write(overlay / "secrets.yaml", secrets)
    print("Non-secret configuration prepared locally. No token read, no push, no cluster/Discord change.")
    if not args.activate:
        print("Activation unchanged; the initial configuration remains paused.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guild-id", required=True)
    parser.add_argument("--owner-id", required=True)
    parser.add_argument("--discord-token-id", required=True, help="Bitwarden secret UUID, NEVER its value")
    parser.add_argument("--backup-password-id", required=True, help="Bitwarden secret UUID, NEVER its value")
    parser.add_argument("--model", help="Codex model ID available to your ChatGPT account")
    parser.add_argument("--activate", action="store_true", help="Set desired replicas to 1 and unsuspend backups in local Git files")
    configure(parser.parse_args())
