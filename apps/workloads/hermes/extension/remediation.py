"""Owner-scoped operational repairs. No shell, arbitrary API patch or storage deletion."""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

DENIED_NAMESPACES = {"kube-system", "kube-public", "kube-node-lease", "argocd-system", "hermes", "cnpg-system",
                     "logging", "monitoring", "local-path-storage", "cert-manager", "elastic-system", "sm-operator-system"}
NAME = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$")
TERMINAL = {"succeeded", "failed", "blocked", "superseded"}


class KubeError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Kubernetes request rejected ({status}); response suppressed")


class KubeClient:
    def __init__(self, endpoint, observer_dir="/var/run/hermes-observer"):
        self.endpoint, self.observer_dir = endpoint.rstrip("/"), Path(observer_dir)
        self.token, self.expires = None, 0

    def _request(self, method, path, body, token):
        context = ssl.create_default_context(cafile=str(self.observer_dir/"ca.crt"))
        request = urllib.request.Request(self.endpoint+path, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Authorization":"Bearer "+token, "Content-Type":"application/json"}, method=method)
        try:
            with urllib.request.urlopen(request, context=context, timeout=15) as response:
                raw = response.read(2*1024*1024+1)
        except urllib.error.HTTPError as error:
            if error.code == 404 and method in {"GET", "DELETE"}:
                return None
            raise KubeError(error.code) from None
        if len(raw) > 2*1024*1024:
            raise ValueError("Kubernetes response exceeds the repair limit")
        if path.split("?",1)[0].endswith("/log"):
            return raw[:16384].decode("utf-8",errors="replace")
        return json.loads(raw) if raw else {}

    def request(self, method, path, body=None):
        if time.time() >= self.expires-60:
            uid, pod, namespace = (os.environ.get(name) for name in ("POD_UID", "POD_NAME", "POD_NAMESPACE"))
            if not uid or not pod or namespace != "hermes":
                raise PermissionError("Pod-bound issuer identity unavailable")
            observer = (self.observer_dir/"token").read_text().strip()
            claims = json.loads(base64.urlsafe_b64decode(observer.split(".")[1]+"==="))
            identity = claims.get("kubernetes.io", {})
            if identity.get("namespace") != namespace or identity.get("pod", {}).get("uid") != uid or identity.get("pod", {}).get("name") != pod or claims.get("sub") != "system:serviceaccount:hermes:hermes-agent":
                raise PermissionError("issuer identity differs from the current Hermes Pod")
            # Kubernetes forbids binding another ServiceAccount's token to this Pod.
            # Keep the separate executor token short-lived and only in memory.
            result = self._request("POST", "/api/v1/namespaces/hermes/serviceaccounts/hermes-remediator/token",
                                   dict(apiVersion="authentication.k8s.io/v1", kind="TokenRequest", spec=dict(
                                       audiences=claims["aud"], expirationSeconds=900)), observer)
            self.token = result["status"]["token"]
            self.expires = datetime.fromisoformat(result["status"]["expirationTimestamp"].replace("Z", "+00:00")).timestamp()
        return self._request(method, path, body, self.token)


def path(api, namespace, resource, name=None):
    if not NAME.fullmatch(namespace) or (name is not None and not NAME.fullmatch(name)):
        raise ValueError("invalid resource identity")
    return api+"/namespaces/"+quote(namespace, safe="")+"/"+resource+("/"+quote(name, safe="") if name else "")


def owner(resource, kind):
    return next((o for o in resource.get("metadata", {}).get("ownerReferences", []) if o.get("controller") and o.get("kind") == kind), None)


def complete(resource):
    return any(c.get("type") == "Complete" and c.get("status") == "True" for c in resource.get("status", {}).get("conditions", []))


def failed(resource):
    return not resource.get("status", {}).get("active") and any(c.get("type") == "Failed" and c.get("status") == "True" for c in resource.get("status", {}).get("conditions", []))


def ready(pod):
    return pod.get("status", {}).get("phase") == "Running" and any(c.get("type") == "Ready" and c.get("status") == "True" for c in pod.get("status", {}).get("conditions", []))


def ephemeral(spec):
    return any("ephemeral" in volume for volume in spec.get("volumes", []))


def matches(expected, actual):
    """Server defaults may add fields; every field supplied by the template must match."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and matches(v, actual[k]) for k,v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(matches(a,b) for a,b in zip(expected,actual))
    return expected == actual


class Remediator:
    def __init__(self, incidents, config, client=None):
        self.incidents, self.store, self.config = incidents, incidents.store, config
        self.policy = config.get("production", {}).get("remediation", {})
        self.client = client or KubeClient(config["channels"]["labops-status"]["cluster"]["endpoint"])
        with self.store.db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS production_repair_grants(
                id TEXT PRIMARY KEY, actor TEXT NOT NULL, incident_id TEXT NOT NULL, cycle INTEGER NOT NULL,
                snapshot TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL);
              CREATE TABLE IF NOT EXISTS production_repairs(
                id TEXT PRIMARY KEY, grant_id TEXT NOT NULL, controller_uid TEXT NOT NULL,
                target TEXT NOT NULL, state TEXT NOT NULL, result TEXT NOT NULL, created REAL NOT NULL,
                UNIQUE(grant_id,controller_uid));
            """)

    def grant(self, ident, cycle, event_id, actor):
        incident = self.incidents.get(ident)
        if not self.policy.get("enabled") or str(actor) != str(self.config["discord"]["owner_id"]) or incident["cycle"] != cycle or incident["payload"]["status"] != "firing":
            raise PermissionError("only the owner can authorize an active incident episode")
        now = time.time()
        snapshot = copy.deepcopy(incident["payload"])
        snapshot["backup_scope"] = self.cronjob_scope(snapshot)
        with self.store.db() as db:
            db.execute("INSERT OR IGNORE INTO production_repair_grants VALUES(?,?,?,?,?,?,?)",
                       (str(event_id), str(actor), ident, cycle, json.dumps(snapshot), now, now+min(900, max(60, self.policy.get("grant_seconds", 900)))))
        return str(event_id)

    def check(self, params, write=False):
        with self.store.db() as db:
            row = db.execute("SELECT * FROM production_repair_grants WHERE id=?", (params["grant_id"],)).fetchone()
        if not row or row["actor"] != str(self.config["discord"]["owner_id"]) or row["incident_id"] != params["incident_id"] or row["cycle"] != params["cycle"]:
            raise PermissionError("no matching owner repair grant")
        current = self.incidents.get(row["incident_id"])
        if current["cycle"] != row["cycle"]:
            raise PermissionError("previous incident episode")
        if write and (not self.policy.get("enabled") or row["expires"] < time.time() or current["payload"]["status"] != "firing"):
            raise PermissionError("repair grant expired, disabled or incident resolved")
        return dict(row, snapshot=json.loads(row["snapshot"]))

    def backup_namespaces(self):
        return set(self.policy.get("backup_cronjobs", {})) | set(self.policy.get("dynamic_backup_namespaces", []))

    def backup_owner(self, namespace, cron):
        """Authorize dynamic backups by their live controller, never a name prefix."""
        if cron['metadata']['name'] in self.policy.get('backup_cronjobs', {}).get(namespace, []):
            return {}
        if namespace not in self.policy.get('dynamic_backup_namespaces', []) or namespace in DENIED_NAMESPACES:
            return None
        ref = owner(cron, 'GameRoom')
        if not ref or ref.get('apiVersion') != 'gaming.bingops.com/v1alpha1' or not NAME.fullmatch(ref.get('name', '')):
            return None
        room = self.client.request('GET', path('/apis/gaming.bingops.com/v1alpha1', namespace, 'gamerooms', ref['name']))
        if not room or room['metadata']['uid'] != ref['uid'] or room['metadata'].get('deletionTimestamp'):
            return None
        spec = room['spec']; world = spec.get('world', {})
        template = cron['spec']['jobTemplate']['spec']['template']
        uid_label = 'gaming.bingops.com/room-uid'
        if (spec.get('game') != 'project-zomboid' or spec.get('state') != 'Running'
                or cron['metadata'].get('labels', {}).get(uid_label) != ref['uid']
                or template.get('metadata', {}).get('labels', {}).get(uid_label) != ref['uid']
                or template.get('metadata', {}).get('labels', {}).get('gaming.bingops.com/world-id') != world.get('id')):
            return None
        containers = template['spec'].get('containers', [])
        if len(containers) != 1 or containers[0].get('command') != ['/usr/local/bin/backup-server']:
            return None
        env = {e['name']: e for e in containers[0].get('env', [])}
        if env.get('RESTIC_REPOSITORY', {}).get('value') != world.get('repository'):
            return None
        for key in ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'RESTIC_PASSWORD']:
            if env.get(key, {}).get('valueFrom', {}).get('secretKeyRef', {}).get('name') != world.get('credentialsSecretRef'):
                return None
        return dict(name=ref['name'], uid=ref['uid'], generation=room['metadata']['generation'])

    def cronjob_scope(self, snapshot):
        result = {}
        for alert in snapshot['alerts']:
            labels = {**snapshot['labels'], **alert['labels']}
            ns, name = labels.get('namespace', ''), labels.get('cronjob', '')
            if (alert['status'] != 'firing' or ns != snapshot['labels'].get('namespace')
                    or ns not in self.backup_namespaces() or ns in DENIED_NAMESPACES or not NAME.fullmatch(name)):
                continue
            cron = self.client.request('GET', path('/apis/batch/v1', ns, 'cronjobs', name))
            if not cron or self.backup_owner(ns, cron) is None:
                continue
            jobs = self.client.request('GET', path('/apis/batch/v1', ns, 'jobs'))['items']
            result[name] = dict(uid=cron['metadata']['uid'], jobs=[dict(name=j['metadata']['name'], uid=j['metadata']['uid'])
                for j in jobs if failed(j) and (owner(j, 'CronJob') or {}).get('uid') == cron['metadata']['uid']])
        return result

    def alert_jobs(self, snapshot, labels):
        ns = labels.get('namespace', '')
        if ns not in self.backup_namespaces() or ns in DENIED_NAMESPACES:
            return []
        name = labels.get('job_name', '')
        if NAME.fullmatch(name):
            job = self.client.request('GET', path('/apis/batch/v1', ns, 'jobs', name))
            return [job] if job else []
        scope = snapshot.get('backup_scope', {}).get(labels.get('cronjob', ''), {})
        jobs = []
        for frozen in scope.get('jobs', []):
            job = self.client.request('GET', path('/apis/batch/v1', ns, 'jobs', frozen['name']))
            if job and job['metadata']['uid'] == frozen['uid'] and (owner(job, 'CronJob') or {}).get('uid') == scope['uid']:
                jobs.append(job)
        return jobs

    def candidates(self, params):
        grant = self.check(params)
        targets, cron_groups = {}, {}
        for alert in grant["snapshot"]["alerts"]:
            if alert["status"] != "firing":
                continue
            labels = {**grant["snapshot"]["labels"], **alert["labels"]}
            ns = labels.get("namespace", "")
            if ns in DENIED_NAMESPACES or not NAME.fullmatch(ns) or ns != grant["snapshot"]["labels"].get("namespace"):
                continue
            pod_name = labels.get("pod")
            if ns in self.policy.get("pod_namespaces", []) and pod_name and NAME.fullmatch(pod_name):
                pod = self.client.request("GET", path("/api/v1", ns, "pods", pod_name))
                if pod and not ready(pod) and not pod["metadata"].get("deletionTimestamp") and not ephemeral(pod.get("spec", {})) and pod.get("spec", {}).get("priorityClassName") not in {"system-node-critical", "system-cluster-critical"}:
                    rs_ref = owner(pod, "ReplicaSet")
                    rs = self.client.request("GET", path("/apis/apps/v1", ns, "replicasets", rs_ref["name"])) if rs_ref else None
                    ref = owner(rs, "Deployment") if rs and rs["metadata"]["uid"] == rs_ref["uid"] else None
                    deployment = self.client.request("GET", path("/apis/apps/v1", ns, "deployments", ref["name"])) if ref else None
                    if deployment and deployment["metadata"]["uid"] == ref["uid"] and not deployment.get("spec", {}).get("paused"):
                        target = dict(operation="replace_unhealthy_pod", namespace=ns, name=pod_name, uid=pod["metadata"]["uid"],
                                      controller=ref["name"], controller_uid=ref["uid"], generation=deployment["metadata"]["generation"])
                        targets[self.target_id(target)] = target
            for job in self.alert_jobs(grant['snapshot'], labels):
                ref = owner(job, 'CronJob') if failed(job) else None
                if not ref or ephemeral(job['spec']['template']['spec']):
                    continue
                cron = self.client.request('GET', path('/apis/batch/v1', ns, 'cronjobs', ref['name']))
                room = self.backup_owner(ns, cron) if cron else None
                job_spec = cron['spec']['jobTemplate']['spec'] if cron else {}
                if (cron and room is not None and cron['metadata']['uid'] == ref['uid']
                        and not cron['spec'].get('suspend') and cron['spec'].get('concurrencyPolicy') == 'Forbid'
                        and not job_spec.get('suspend') and not job_spec.get('manualSelector')
                        and not job_spec.get('selector') and not ephemeral(job_spec['template']['spec'])):
                    key = (ns, ref['uid'])
                    target = cron_groups.setdefault(key, dict(operation='recover_backup_cronjob', namespace=ns, name=ref['name'],
                        controller_uid=ref['uid'], generation=cron['metadata']['generation'], jobs=[]))
                    if room:
                        target['gameroom'] = room
                    target['jobs'].append(dict(name=job['metadata']['name'], uid=job['metadata']['uid']))
        for target in cron_groups.values():
            target["jobs"] = sorted({j["uid"]:j for j in target["jobs"]}.values(), key=lambda j:j["uid"])
            targets[self.target_id(target)] = target
        return targets

    @staticmethod
    def target_id(target):
        return hashlib.sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()[:24]

    def execute(self, params):
        self.check(params, write=True)
        target = self.candidates(params).get(params["target_id"])
        operation_id = hashlib.sha256((params["grant_id"]+":"+params["target_id"]).encode()).hexdigest()[:24]
        with self.store.db() as db:
            existing = db.execute("SELECT id FROM production_repairs WHERE id=?", (operation_id,)).fetchone()
        if existing:
            return self.status({**params, "operation_id":operation_id})
        if not target:
            raise PermissionError("target is no longer an eligible incident resource")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM production_repairs WHERE grant_id=? AND controller_uid=?", (params["grant_id"], target["controller_uid"])).fetchone()
            if existing:
                return dict(operation_id=existing[0], state="already_requested", detail="One attempt per controller and owner click")
            count = db.execute("SELECT count(*) FROM production_repairs WHERE grant_id=?", (params["grant_id"],)).fetchone()[0]
            if count >= min(3, max(1, self.policy.get("max_actions", 3))):
                raise PermissionError("owner grant action budget exhausted")
            db.execute("INSERT INTO production_repairs VALUES(?,?,?,?,?,?,?)", (operation_id, params["grant_id"], target["controller_uid"], json.dumps(target), "prepared", "{}", time.time()))
        return self.status({**params, "operation_id":operation_id})

    def save(self, ident, state, result):
        with self.store.db() as db:
            db.execute("UPDATE production_repairs SET state=?,result=? WHERE id=?", (state, json.dumps(result), ident))

    def status(self, params):
        grant = self.check(params)
        with self.store.db() as db:
            row = db.execute("SELECT * FROM production_repairs WHERE id=? AND grant_id=?", (params["operation_id"], params["grant_id"])).fetchone()
        if not row:
            raise PermissionError("operation belongs to another grant")
        state, result, target = row["state"], json.loads(row["result"]), json.loads(row["target"])
        try:
            if state not in TERMINAL:
                if time.time()-row["created"] > 900:
                    state, result = "blocked", dict(detail="Verification deadline exceeded; existing resources retained")
                elif target["operation"] == "replace_unhealthy_pod":
                    state, result = self.pod_status(params, row["id"], target, state, result)
                else:
                    state, result = self.backup_status(params, row["id"], target, state, result)
                self.save(row["id"], state, result)
        except (KubeError, PermissionError) as error:
            state, result = "blocked", dict(error=type(error).__name__, http_status=getattr(error, "status", None), detail="No forced fallback or additional resource mutation")
            self.save(row["id"], state, result)
        current = self.incidents.get(grant["incident_id"])
        return dict(operation_id=row["id"], operation=target["operation"], namespace=target["namespace"], target=target["name"], state=state,
                    result=result, source_alert_status=current["payload"]["status"], verified_incident_resolved=current["payload"]["status"] == "resolved")

    def pod_status(self, params, ident, target, state, result):
        ns = target["namespace"]
        deployment = self.client.request("GET", path("/apis/apps/v1", ns, "deployments", target["controller"]))
        if not deployment or deployment["metadata"]["uid"] != target["controller_uid"] or deployment["metadata"]["generation"] != target["generation"]:
            return "superseded", dict(detail="Controller identity or desired generation changed")
        pod = self.client.request("GET", path("/api/v1", ns, "pods", target["name"]))
        if state == "prepared":
            self.check(params, write=True)
            if not pod:
                return "superseded", dict(detail="Original Pod was already replaced")
            if pod and pod["metadata"]["uid"] != target["uid"]:
                return "superseded", dict(detail="Pod identity changed")
            pods = self.client.request("GET", path("/api/v1", ns, "pods"))["items"]
            result = dict(previous_pods=[p["metadata"]["uid"] for p in pods])
            self.save(ident, "evicting", result)  # Durable intent precedes mutation.
            state = "evicting"
        if pod and not pod["metadata"].get("deletionTimestamp"):
            self.check(params, write=True)
            if pod["metadata"]["uid"] != target["uid"]:
                return "superseded", dict(detail="Pod identity changed")
            if ready(pod) or ephemeral(pod.get("spec", {})):
                return "blocked", dict(detail="Pod recovered or requires protected ephemeral storage")
            self.client.request("POST", path("/api/v1", ns, "pods", target["name"])+"/eviction", dict(
                apiVersion="policy/v1", kind="Eviction", metadata=dict(name=target["name"], namespace=ns),
                deleteOptions=dict(preconditions=dict(uid=target["uid"]), gracePeriodSeconds=30)))
        pods = self.client.request("GET", path("/api/v1", ns, "pods"))["items"]
        for replacement in pods:
            if replacement["metadata"]["uid"] in result.get("previous_pods", []) or not ready(replacement):
                continue
            ref = owner(replacement, "ReplicaSet")
            rs = self.client.request("GET", path("/apis/apps/v1", ns, "replicasets", ref["name"])) if ref else None
            parent = owner(rs, "Deployment") if rs and rs["metadata"]["uid"] == ref["uid"] else None
            replicas = deployment.get("spec", {}).get("replicas", 1)
            if parent and parent["uid"] == target["controller_uid"] and deployment.get("status", {}).get("availableReplicas", 0) >= replicas and (not pod or pod["metadata"].get("deletionTimestamp")):
                return "succeeded", dict(replacement_pod=replacement["metadata"]["name"], ready=True, desired_replicas=replicas)
        return state, result

    def backup_status(self, params, ident, target, state, result):
        ns = target["namespace"]
        cron = self.client.request("GET", path("/apis/batch/v1", ns, "cronjobs", target["name"]))
        if not cron or cron["metadata"]["uid"] != target["controller_uid"] or cron["metadata"]["generation"] != target["generation"] or cron["spec"].get("suspend"):
            return "superseded", dict(detail="CronJob identity, generation or suspension changed")
        if target.get('gameroom') and self.backup_owner(ns, cron) != target['gameroom']:
            return 'superseded', dict(detail='GameRoom identity, intent or backup ownership changed')
        jobs = self.client.request("GET", path("/apis/batch/v1", ns, "jobs"))["items"]
        siblings = [j for j in jobs if (owner(j, "CronJob") or {}).get("uid") == target["controller_uid"]]
        if state == "prepared":
            self.check(params, write=True)
            current_failed = [j for j in siblings if any(j["metadata"]["uid"] == t["uid"] for t in target["jobs"]) and failed(j)]
            if not current_failed:
                return "superseded", dict(detail="Original failed Job records already absent or changed")
            latest_failure = max(max((c.get("lastTransitionTime", "") for c in j.get("status", {}).get("conditions", []) if c.get("type") == "Failed"), default=j["metadata"].get("creationTimestamp", "")) for j in current_failed)
            template = cron["spec"]["jobTemplate"]["spec"]["template"]["spec"]
            if ephemeral(template):
                return "blocked", dict(detail="Ephemeral PVC template is outside the repair scope")
            succeeded = [j for j in siblings if complete(j) and j.get("status", {}).get("completionTime", "") > latest_failure and matches(template, j["spec"]["template"]["spec"])]
            active = [j for j in siblings if not complete(j) and not failed(j) and not j["metadata"].get("deletionTimestamp")]
            if succeeded:
                job = max(succeeded, key=lambda j:j["metadata"].get("creationTimestamp", ""))
            elif active:
                job = active[0]  # Observe the existing writer; never start a parallel backup.
                if len(active) != 1 or not matches(template, job["spec"]["template"]["spec"]):
                    return "blocked", dict(detail="Existing writer or template requires manual verification")
            else:
                if cron.get("status", {}).get("active"):
                    return "blocked", dict(detail="CronJob reports an active writer not visible in the Job snapshot")
                from croniter import croniter
                now = datetime.now(ZoneInfo(cron["spec"].get("timeZone", "UTC")))
                if croniter(cron["spec"]["schedule"], now).get_next(datetime).timestamp()-time.time() < 60:
                    return "blocked", dict(detail="Scheduled backup is imminent; no extra writer started")
                name = "hermes-repair-"+ident
                job = self.client.request("GET", path("/apis/batch/v1", ns, "jobs", name))
                if not job:
                    metadata = copy.deepcopy(cron["spec"]["jobTemplate"].get("metadata", {}))
                    metadata.update(name=name, namespace=ns, ownerReferences=[dict(apiVersion="batch/v1", kind="CronJob", name=target["name"], uid=target["controller_uid"], controller=True, blockOwnerDeletion=False)])
                    metadata.setdefault("labels", {})["labops.bingops.com/repair"] = ident
                    body = dict(apiVersion="batch/v1", kind="Job", metadata=metadata, spec=copy.deepcopy(cron["spec"]["jobTemplate"]["spec"]))
                    # The exact trusted template is reused; the model supplies no spec.
                    self.save(ident, "creating_backup", dict(job_name=name))
                    job = self.client.request("POST", path("/apis/batch/v1", ns, "jobs"), body)
                if job["metadata"].get("labels", {}).get("labops.bingops.com/repair") != ident or (owner(job, "CronJob") or {}).get("uid") != target["controller_uid"] or not matches(template, job["spec"]["template"]["spec"]):
                    return "blocked", dict(detail="Existing retry Job does not match the authorized template")
            result = dict(job_name=job["metadata"]["name"], job_uid=job["metadata"]["uid"])
            state = "waiting_backup"
        if state == "creating_backup":
            job = self.client.request("GET", path("/apis/batch/v1", ns, "jobs", result["job_name"]))
            if not job:
                # The POST was not accepted; retry its same deterministic name.
                return self.backup_status(params, ident, target, "prepared", {})
            if job["metadata"].get("labels", {}).get("labops.bingops.com/repair") != ident or (owner(job, "CronJob") or {}).get("uid") != target["controller_uid"] or not matches(cron["spec"]["jobTemplate"]["spec"]["template"]["spec"], job["spec"]["template"]["spec"]):
                return "blocked", dict(detail="Retry acknowledgement cannot be safely recovered")
            result = dict(job_name=job["metadata"]["name"], job_uid=job["metadata"]["uid"])
            state = "waiting_backup"
        job = self.client.request("GET", path("/apis/batch/v1", ns, "jobs", result["job_name"]))
        if not job or job["metadata"]["uid"] != result["job_uid"]:
            return "superseded", dict(detail="Observed backup Job disappeared or changed identity")
        if failed(job):
            return "failed", dict(job_name=job["metadata"]["name"], job_uid=job["metadata"]["uid"], detail="Backup retry failed; original evidence retained")
        if not complete(job):
            return state, result
        self.check(params, write=True)
        retired = []
        for previous in target["jobs"]:
            old = self.client.request("GET", path("/apis/batch/v1", ns, "jobs", previous["name"]))
            if old:
                if old["metadata"]["uid"] != previous["uid"] or not failed(old) or (owner(old, "CronJob") or {}).get("uid") != target["controller_uid"]:
                    return "blocked", dict(detail="Historical Job changed; no further cleanup")
                self.client.request("DELETE", path("/apis/batch/v1", ns, "jobs", previous["name"]), dict(
                    apiVersion="v1", kind="DeleteOptions", propagationPolicy="Orphan", preconditions=dict(uid=previous["uid"], resourceVersion=old["metadata"]["resourceVersion"])))
            retired.append(previous["name"])
        return "succeeded", dict(backup_job=job["metadata"]["name"], job_uid=job["metadata"]["uid"], backup_complete=True, retired_failed_jobs=retired,
                                 detail="Failed Job records retired; dependent Pods/logs and volumes retained")
