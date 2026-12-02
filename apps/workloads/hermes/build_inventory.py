#!/usr/bin/env python3
"""Derive release-comparison inputs from first-party, non-secret LabOps pins."""
import argparse
from pathlib import Path
import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CHARTS = {
    "traefik": ("traefik/traefik-helm-chart", "v"),
    "cert-manager": ("cert-manager/cert-manager", ""),
    "cloudnative-pg": ("cloudnative-pg/charts", "cloudnative-pg-v"),
    "monitoring": ("prometheus-community/helm-charts", "kube-prometheus-stack-"),
    "authentik": ("goauthentik/helm", "authentik-"),
    "bitwarden-secrets-manager": ("bitwarden/helm-charts", "sm-operator-"),
}


class IndentedDumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def build():
    repositories = []
    for application, (repo, prefix) in CHARTS.items():
        data = yaml.safe_load((ROOT / f"apps/gitops/clusters/labprod/{application}.yaml").read_text())
        spec = data["spec"]["source"]
        repositories.append(dict(repo=repo, installed=prefix + str(spec["targetRevision"]), tag_prefix=prefix,
                                 component=spec["chart"], version_kind="chart"))
    argo = yaml.safe_load((ROOT / "apps/argocd/clusters/labprod/kustomization.yaml").read_text())["helmCharts"][0]
    repositories.append(dict(repo="argoproj/argo-helm", installed="argo-cd-"+str(argo["version"]), tag_prefix="argo-cd-", component="argo-cd", version_kind="chart"))
    capi = list(yaml.safe_load_all((ROOT / "capi/clusters/labprod.yaml").read_text()))
    for resource in capi:
        if resource and resource["kind"] in {"KubeadmControlPlane", "TalosControlPlane"}:
            repositories.append(dict(repo="kubernetes/kubernetes", installed=resource["spec"]["version"], component="Kubernetes", version_kind="application"))
    # Talos version is explicit in the CAPI installer image, not the CAPI provider chart.
    import re
    raw = (ROOT / "capi/clusters/labprod.yaml").read_text()
    talos = re.search(r"factory\.talos\.dev/[^\s]+:(v[0-9.]+)", raw)
    if talos:
        repositories.append(dict(repo="siderolabs/talos", installed=talos[1], component="Talos", version_kind="application"))
    hermes = yaml.safe_load((HERE / "clusters/labprod/values.yaml").read_text())
    repositories.append(dict(repo="NousResearch/hermes-agent", installed=hermes["image"]["tag"], component="Hermes", version_kind="application"))
    for path, repo, image_prefix in [("romm.yaml", "rommapp/romm", "rommapp/romm:")]:
        raw = (ROOT / "apps/workloads/rom/base" / path).read_text()
        match = re.search(re.escape(image_prefix) + r"([^\s]+)", raw)
        if match:
            repositories.append(dict(repo=repo, installed=match[1], component="RomM", version_kind="application"))
    return yaml.dump(dict(repositories=repositories), Dumper=IndentedDumper, allow_unicode=True, sort_keys=False, explicit_start=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = HERE / "clusters/labprod/inventory.yaml"
    content = build()
    if args.check:
        if not output.exists() or output.read_text() != content:
            raise SystemExit("Hermes release inventory is stale; run build_inventory.py")
    else:
        output.write_text(content)
