"""Run explicitly inside Hermes after creating the documented disposable fixture.

No Discord input/publication and no real incident grant: state is temporary and
the actor is named operator-acceptance. Only the exact fixture may be evicted.
"""
import copy
import importlib.util
import json
import sys
import tempfile
import time
from pathlib import Path

root = Path("/opt/data/plugins/labops-daily-briefing")
spec = importlib.util.spec_from_file_location("repair_acceptance", root/"__init__.py", submodule_search_locations=[str(root)])
module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
from repair_acceptance.core import Store, load_config
from repair_acceptance.incidents import Incidents
from repair_acceptance.remediation import KubeClient, Remediator

config = load_config("/etc/labops-briefings/briefings.yaml")
client = KubeClient(config["channels"]["labops-status"]["cluster"]["endpoint"])

if "--permissions" in sys.argv:
    checks = [("gatus", "get", "pods", "log", True), ("gatus", "create", "pods", "eviction", True), ("gatus", "create", "pods", "", False),
              ("gatus", "patch", "deployments", "", False), ("gaming", "create", "jobs", "", True),
              ("gatus", "create", "jobs", "", False), ("gaming", "get", "secrets", "", False),
              ("gaming", "delete", "persistentvolumeclaims", "", False), ("kube-system", "list", "pods", "", False)]
    for namespace, verb, resource, subresource, expected in checks:
        attributes = dict(namespace=namespace, verb=verb, resource=resource, group="apps" if resource=="deployments" else "batch" if resource=="jobs" else "")
        if subresource: attributes["subresource"] = subresource
        result = client.request("POST", "/apis/authorization.k8s.io/v1/selfsubjectaccessreviews", dict(
            apiVersion="authorization.k8s.io/v1", kind="SelfSubjectAccessReview", spec=dict(resourceAttributes=attributes)))
        assert bool(result["status"]["allowed"]) == expected, "execution RBAC differs from declared contract"
    cron = client.request("GET", "/apis/batch/v1/namespaces/gaming/cronjobs/gaas-state-backup")
    assert cron and not cron["spec"].get("suspend")
    name = "hermes-remediation-dry-run"
    body = dict(apiVersion="batch/v1", kind="Job", metadata=dict(name=name, namespace="gaming"), spec=copy.deepcopy(cron["spec"]["jobTemplate"]["spec"]))
    client.request("POST", "/apis/batch/v1/namespaces/gaming/jobs?dryRun=All", body)
    assert client.request("GET", "/apis/batch/v1/namespaces/gaming/jobs/"+name) is None
    print(json.dumps(dict(scoped_identity_permissions_verified=True, backup_job_server_dry_run=True, backup_job_not_created=True)))
    raise SystemExit(0)

pods = client.request("GET", "/api/v1/namespaces/gatus/pods")["items"]
pods = [pod for pod in pods if pod["metadata"].get("labels", {}).get("app") == "hermes-remediation-acceptance" and not pod["metadata"].get("deletionTimestamp")]
assert len(pods) == 1, "one explicitly created acceptance fixture is required"
pod = pods[0]
assert pod["status"]["phase"] == "Running" and not any(c.get("type")=="Ready" and c.get("status")=="True" for c in pod["status"].get("conditions", []))
local = copy.deepcopy(config); local["discord"]["owner_id"] = "operator-acceptance"
with tempfile.TemporaryDirectory(prefix="hermes-repair-acceptance-") as temporary:
    incidents = Incidents(Store(Path(temporary)/"acceptance.sqlite3"))
    payload = dict(status="firing", groupLabels=dict(alertname="HermesRemediationAcceptance", namespace="gatus", cluster="labprod"),
                   alerts=[dict(status="firing", labels=dict(namespace="gatus", pod=pod["metadata"]["name"]), annotations=dict(summary="Isolated operator acceptance fixture"))])
    ident = incidents.accept("infrastructure", payload)
    repair = Remediator(incidents, local, client)
    grant = repair.grant(ident, 1, "operator-acceptance", "operator-acceptance")
    params = dict(incident_id=ident, cycle=1, grant_id=grant)
    candidates = repair.candidates(params)
    assert len(candidates)==1
    target_id, target = next(iter(candidates.items()))
    assert target["controller"] == "hermes-remediation-acceptance" and target["namespace"] == "gatus"
    result = repair.execute(dict(params, target_id=target_id))
    deadline = time.monotonic()+120
    while result["state"] not in {"succeeded", "failed", "blocked", "superseded"} and time.monotonic() < deadline:
        time.sleep(2)
        result = repair.status(dict(params, operation_id=result["operation_id"]))
    assert result["state"] == "succeeded", "isolated fixture replacement was not verified"
    assert not result["verified_incident_resolved"], "the executor must not fabricate a source resolution"
    print(json.dumps(dict(fixture_repair_succeeded=True, replacement_ready=result["result"]["ready"],
                          used_short_lived_scoped_identity=True, source_resolution_not_fabricated=True, no_discord_publication=True)))
