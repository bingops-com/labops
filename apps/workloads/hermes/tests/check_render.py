"""Validate the complete Kustomize/Helm render read from stdin."""
import sys
import yaml


def check(documents):
    docs = [doc for doc in documents if doc]
    deploy = next(doc for doc in docs if doc["kind"] == "Deployment" and doc["metadata"]["name"] == "hermes-agent")
    assert deploy["metadata"]["namespace"] == "hermes"
    assert deploy["spec"]["replicas"] in {0, 1}
    assert deploy["spec"]["strategy"]["type"] == "Recreate"
    pod = deploy["spec"]["template"]["spec"]
    script_mount=next(m for m in pod['containers'][0]['volumeMounts'] if m['mountPath']=='/opt/data/scripts/labops-music')
    assert script_mount['name']=='briefing-extension' and script_mount['readOnly'] is True
    inbox_mount=next(m for m in pod['containers'][0]['volumeMounts'] if m['mountPath']=='/opt/data/scripts/labops-inbox')
    assert inbox_mount['name']=='briefing-extension' and inbox_mount['readOnly'] is True
    radar_mount=next(m for m in pod['containers'][0]['volumeMounts'] if m['mountPath']=='/opt/data/scripts/labops-trends')
    assert radar_mount['name']=='briefing-extension' and radar_mount['readOnly'] is True
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"]
    maps = {doc["metadata"]["name"] for doc in docs if doc["kind"] == "ConfigMap"}
    extension_map = next(doc for doc in docs if doc['kind']=='ConfigMap' and 'production_ui.py' in doc.get('data',{}))
    assert 'ServerSideApply=true' in extension_map['metadata'].get('annotations',{}).get('argocd.argoproj.io/sync-options',''), 'Large extension ConfigMaps must not use the 256 KiB last-applied annotation'
    for volume in pod["volumes"]:
        if "configMap" in volume:
            assert volume["configMap"]["name"] in maps
            if volume["name"].startswith("briefing-"):
                assert volume["configMap"]["name"].split("-")[-1] not in {"config", "extension"}, "Kustomize content hash must trigger rollouts"
    for container in pod["initContainers"] + pod["containers"]:
        assert container["securityContext"]["allowPrivilegeEscalation"] is False
        assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    auth = next(c for c in pod["initContainers"] if c["name"] == "auth-device-login")
    assert any(e["name"] == "DEVICE_FLOW_KIND" and e["value"] == "openai-codex" for e in auth["env"])
    assert not any(e["name"] == "OPENAI_API_KEY" for e in auth["env"])
    assert not {doc["kind"] for doc in docs} & {"HTTPRoute", "ExternalSecret"}
    policy_map = next(doc for doc in docs if doc["kind"] == "ConfigMap" and "briefings.yaml" in doc.get("data", {}))
    configuration = yaml.safe_load(policy_map['data']['briefings.yaml'])
    spotify_enabled = configuration.get('spotify', {}).get('enabled', False)
    ingresses = [doc for doc in docs if doc['kind'] == 'Ingress']
    services = [doc for doc in docs if doc['kind'] == 'Service']
    assert {s['metadata']['name'] for s in services} == ({'hermes-alerts', 'hermes-spotify'} if spotify_enabled else {'hermes-alerts'})
    assert len(ingresses) == int(spotify_enabled)
    if spotify_enabled:
        rule = ingresses[0]['spec']['rules'][0]
        assert len(ingresses[0]['spec']['rules']) == 1 and rule['host'] == 'lab.bingo'
        assert rule['http']['paths'] == [dict(path='/integrations/spotify/callback', pathType='Exact', backend=dict(service=dict(name='hermes-spotify', port=dict(name='oauth'))))]
    for service in services:
        assert service['spec']['type'] == 'ClusterIP'
        name, port = ('alerts', 8788) if service['metadata']['name'] == 'hermes-alerts' else ('oauth', 8790)
        assert service['spec']['ports'] == [dict(name=name, port=port, targetPort=port, protocol='TCP')]
        assert all(deploy['spec']['template']['metadata']['labels'].get(k) == v for k,v in service['spec']['selector'].items())
    for secret in [doc for doc in docs if doc["kind"] == "Secret"]:
        assert not secret.get("data") and not secret.get("stringData")
    for role in [doc for doc in docs if doc["kind"] in {"Role", "ClusterRole"} and "observer" in doc["metadata"]["name"]]:
        assert all(set(rule["verbs"]) <= {"get", "list", "watch"} for rule in role["rules"])
        assert all("secrets" not in rule["resources"] for rule in role["rules"])
        if role["kind"] == "Role":
            assert role["metadata"]["namespace"] == "argocd-system"
    backup = next(doc for doc in docs if doc["kind"] == "CronJob" and doc["metadata"]["name"] == "hermes-backup")
    policy_map = next(doc for doc in docs if doc["kind"] == "ConfigMap" and "briefings.yaml" in doc.get("data", {}))
    policy = yaml.safe_load(policy_map["data"]["briefings.yaml"])["production"]["remediation"]
    allowed_namespaces = (set(policy["pod_namespaces"]) | set(policy["backup_cronjobs"]) | set(policy.get("dynamic_backup_namespaces", []))) if policy.get("enabled") else set()
    repair_roles = [doc for doc in docs if doc["kind"] == "Role" and doc["metadata"]["name"] == "hermes-remediation"]
    assert {doc["metadata"]["namespace"] for doc in repair_roles} == allowed_namespaces
    for role in repair_roles:
        assert all(set(rule["resources"]) <= {"pods", "pods/log", "pods/eviction", "deployments", "replicasets", "jobs", "cronjobs", "gamerooms"} for rule in role["rules"])
        assert all(not set(rule["verbs"]) & {"patch", "update", "*"} for rule in role["rules"])
    env = next(c for c in pod["containers"] if c["name"] == "hermes-agent")["env"]
    for key, field in [("POD_UID", "metadata.uid"), ("POD_NAME", "metadata.name"), ("POD_NAMESPACE", "metadata.namespace")]:
        assert next(e for e in env if e["name"] == key)["valueFrom"]["fieldRef"]["fieldPath"] == field
    assert backup["spec"]["suspend"] == (deploy["spec"]["replicas"] == 0)
    assert backup["spec"]["timeZone"] == "Europe/Paris"
    backup_pod = backup["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    snapshot = next(c for c in backup_pod["initContainers"] if c["name"] == "snapshot")
    assert not next(m for m in snapshot["volumeMounts"] if m["name"] == "data").get("readOnly", False), "SQLite WAL sidecar creation requires a writable mount even with mode=ro"
    assert all(m["name"] != "data" for c in backup_pod["containers"] for m in c["volumeMounts"])
    print("PASS: namespace, hash rollouts, restricted init containers, OAuth, disabled Spotify callback absent, internal authenticated alerts, read-only observer, backup activation.")


if __name__ == "__main__":
    check(yaml.safe_load_all(sys.stdin))
