#!/usr/bin/env python3
"""Prepare dedicated incident credentials by UUID only; never read token values."""
import argparse
import uuid
from pathlib import Path
import yaml

from configure import IndentedDumper, atomic_write

ROOT = Path(__file__).resolve().parent


def configure(args, overlay=ROOT/"clusters/labprod", monitoring_path=ROOT.parents[1]/"platform/observability/labprod/hermes-secret.yaml"):
    path = overlay/"production-secrets.yaml"
    documents = [item for item in yaml.safe_load_all(path.read_text()) if item]
    if args.relay_token_id:
        uuid.UUID(args.relay_token_id)
        next(d for d in documents if d["metadata"]["name"] == "hermes-alerts")["spec"]["map"][0]["bwSecretId"] = args.relay_token_id
    content = yaml.dump_all(documents, Dumper=IndentedDumper, sort_keys=False, allow_unicode=True, explicit_start=True)
    atomic_write(path, content)
    values_path = overlay/"values.yaml"
    values = yaml.safe_load(values_path.read_text())
    annotations = values.setdefault("podAnnotations", {})
    if args.relay_token_id:
        annotations["labops.bingops.com/relay-credential-revision"] = args.relay_token_id
    atomic_write(values_path, yaml.dump(values, Dumper=IndentedDumper, sort_keys=False, explicit_start=True))
    if args.relay_token_id:
        monitoring = monitoring_path
        data = yaml.safe_load(monitoring.read_text())
        data["spec"]["map"][0]["bwSecretId"] = args.relay_token_id
        atomic_write(monitoring, yaml.dump(data, Dumper=IndentedDumper, sort_keys=False, explicit_start=True))
    print("Non-secret production mappings prepared locally. No credential read or external change.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--relay-token-id", help="Bitwarden UUID for the dedicated internal relay bearer")
    args = parser.parse_args()
    if not args.relay_token_id:
        parser.error("provide at least one secret item UUID, never its value")
    configure(args)
