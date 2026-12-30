"""Direct actions against a deterministic fake API; no production writes."""
import base64
import copy
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from test_briefings import Store
from test_production import alert
from labops_daily_test.incidents import Incidents
from labops_daily_test.remediation import DENIED_NAMESPACES, KubeClient, KubeError, Remediator


def owned(kind, name, uid):
    return dict(apiVersion="batch/v1" if kind=="CronJob" else "apps/v1", kind=kind, name=name, uid=uid, controller=True)


class FakeKube:
    def __init__(self):
        self.objects, self.calls, self.pdb = {}, [], False

    def request(self, method, path, body=None):
        self.calls.append((method, path, copy.deepcopy(body)))
        if method == "GET":
            if path.endswith(("/pods", "/jobs")):
                return dict(items=[copy.deepcopy(v) for k,v in self.objects.items() if k.startswith(path+"/")])
            return copy.deepcopy(self.objects.get(path))
        if path.endswith("/eviction"):
            if self.pdb: raise KubeError(429)
            pod_path=path.removesuffix("/eviction");old=self.objects[pod_path]
            assert body["deleteOptions"]["preconditions"]["uid"] == old["metadata"]["uid"]
            replacement=copy.deepcopy(old);replacement["metadata"].update(name=old["metadata"]["name"]+"-new",uid=old["metadata"]["uid"]+"-new")
            replacement["status"]=dict(phase="Running", conditions=[dict(type="Ready",status="True")])
            del self.objects[pod_path]; self.objects[pod_path+"-new"]=replacement
            for key, resource in self.objects.items():
                if "/deployments/" in key:resource["status"]=dict(availableReplicas=1)
            return dict(status="Success")
        if method == "POST" and path.endswith("/jobs"):
            job=copy.deepcopy(body);job["metadata"].update(uid="retry-uid",resourceVersion="1",creationTimestamp="2026-12-02T12:00:00Z")
            job["status"]={}; self.objects[path+"/"+job["metadata"]["name"]]=job
            return copy.deepcopy(job)
        if method == "DELETE" and "/jobs/" in path:
            assert body["propagationPolicy"] == "Orphan"
            if path in self.objects:
                assert body["preconditions"]["uid"]==self.objects[path]["metadata"]["uid"]
                del self.objects[path]
            return dict(status="Success")
        raise AssertionError("Unexpected write endpoint")

    def deployment(self, pod="broken", controller="app"):
        ref=owned("ReplicaSet",controller+"-rs",controller+"-rs-uid")
        self.objects["/api/v1/namespaces/example/pods/"+pod]=dict(metadata=dict(name=pod,uid=pod+"-uid",ownerReferences=[ref]),spec=dict(containers=[dict(name="app",image="TEST_ONLY")]),status=dict(phase="Running",conditions=[dict(type="Ready",status="False")]))
        self.objects["/apis/apps/v1/namespaces/example/replicasets/"+controller+"-rs"]=dict(metadata=dict(uid=ref["uid"],ownerReferences=[owned("Deployment",controller,controller+"-uid")]))
        self.objects["/apis/apps/v1/namespaces/example/deployments/"+controller]=dict(metadata=dict(name=controller,uid=controller+"-uid",generation=1),spec=dict(replicas=1),status=dict(availableReplicas=0))

    def backup(self):
        template=dict(spec=dict(containers=[dict(name="backup",image="TEST_ONLY",command=["backup"])],restartPolicy="Never"))
        self.objects["/apis/batch/v1/namespaces/example/cronjobs/backup"]=dict(metadata=dict(name="backup",uid="cron-uid",generation=1),spec=dict(schedule="0 0 1 1 *",concurrencyPolicy="Forbid",jobTemplate=dict(spec=dict(template=template))))
        self.objects["/apis/batch/v1/namespaces/example/jobs/failed-backup"]=dict(metadata=dict(name="failed-backup",uid="failed-uid",resourceVersion="1",creationTimestamp="2026-12-02T10:00:00Z",ownerReferences=[owned("CronJob","backup","cron-uid")]),spec=dict(template=copy.deepcopy(template)),status=dict(failed=1,conditions=[dict(type="Failed",status="True",lastTransitionTime="2026-12-02T11:00:00Z")]))


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/"state.db");self.incidents=Incidents(self.store);self.api=FakeKube()
        self.config=dict(discord=dict(owner_id="owner"),production=dict(remediation=dict(enabled=True,pod_namespaces=["example"],backup_cronjobs=dict(example=["backup"]),grant_seconds=900,max_actions=3)),channels={"labops-status":dict(cluster=dict(endpoint="https://example.invalid"))})
        self.repair=Remediator(self.incidents,self.config,self.api)

    def grant(self, labels, event="test-click"):
        payload=alert();payload["alerts"][0]["labels"].update(namespace="example",**labels)
        ident=self.incidents.accept("critical",payload)
        grant=self.repair.grant(ident,1,event,"owner")
        return dict(incident_id=ident,cycle=1,grant_id=grant)

    def dynamic_backup(self):
        self.api.backup()
        self.config['production']['remediation'].update(dynamic_backup_namespaces=['example'], backup_cronjobs={})
        cron = self.api.objects['/apis/batch/v1/namespaces/example/cronjobs/backup']
        ref = dict(apiVersion='gaming.bingops.com/v1alpha1', kind='GameRoom', name='room', uid='room-uid', controller=True)
        cron['metadata'].update(ownerReferences=[ref], labels={'gaming.bingops.com/room-uid': 'room-uid'})
        template = cron['spec']['jobTemplate']['spec']['template']
        template['metadata'] = dict(labels={'gaming.bingops.com/room-uid': 'room-uid', 'gaming.bingops.com/world-id': 'world'})
        template['spec']['containers'][0].update(command=['/usr/local/bin/backup-server'], env=[
            dict(name='RESTIC_REPOSITORY', value='s3:https://example.invalid/bucket/world'),
            *[dict(name=k, valueFrom=dict(secretKeyRef=dict(name='world-lease', key=k))) for k in ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'RESTIC_PASSWORD']]])
        self.api.objects['/apis/gaming.bingops.com/v1alpha1/namespaces/example/gamerooms/room'] = dict(
            metadata=dict(name='room', uid='room-uid', generation=1), spec=dict(game='project-zomboid', state='Running',
            world=dict(id='world', repository='s3:https://example.invalid/bucket/world', credentialsSecretRef='world-lease')))
        return cron

    def test_dynamic_backup_requires_live_gameroom_ownership_and_stops_after_intent_changes(self):
        cron = self.dynamic_backup()
        params = self.grant(dict(job_name='failed-backup'))
        targets = self.repair.candidates(params)
        self.assertEqual(len(targets), 1)
        target = next(iter(targets))
        self.assertEqual(targets[target]['gameroom']['uid'], 'room-uid')
        cron['metadata']['labels']['gaming.bingops.com/room-uid'] = 'unrelated-room'
        self.assertEqual(self.repair.candidates(params), {})
        cron['metadata']['labels']['gaming.bingops.com/room-uid'] = 'room-uid'
        first = self.repair.execute(dict(params, target_id=target))
        self.api.objects['/apis/gaming.bingops.com/v1alpha1/namespaces/example/gamerooms/room']['spec']['state'] = 'Suspended'
        result = self.repair.status(dict(params, operation_id=first['operation_id']))
        self.assertEqual(result['state'], 'superseded')
        self.assertFalse(any(m == 'DELETE' for m,p,b in self.api.calls))

    def test_cronjob_only_alert_freezes_failed_job_members_at_the_owner_click(self):
        self.dynamic_backup()
        params = self.grant(dict(cronjob='backup'))
        self.assertEqual(len(self.repair.candidates(params)), 1)
        extra = copy.deepcopy(self.api.objects['/apis/batch/v1/namespaces/example/jobs/failed-backup'])
        extra['metadata'].update(name='later-failure', uid='later-uid')
        self.api.objects['/apis/batch/v1/namespaces/example/jobs/later-failure'] = extra
        targets = list(self.repair.candidates(params).values())
        self.assertEqual(targets[0]['jobs'], [dict(name='failed-backup', uid='failed-uid')])
        self.api.objects['/apis/batch/v1/namespaces/example/jobs/failed-backup']['metadata']['uid'] = 'replacement'
        self.assertEqual(self.repair.candidates(params), {})

    def test_dynamic_backup_rejects_foreign_repository_or_secret(self):
        cron = self.dynamic_backup()
        params = self.grant(dict(job_name='failed-backup'))
        env = cron['spec']['jobTemplate']['spec']['template']['spec']['containers'][0]['env']
        env[0]['value'] = 's3:https://example.invalid/another/world'
        self.assertEqual(self.repair.candidates(params), {})
        env[0]['value'] = 's3:https://example.invalid/bucket/world'
        env[1]['valueFrom']['secretKeyRef']['name'] = 'parent-storage-credentials'
        self.assertEqual(self.repair.candidates(params), {})
        self.assertTrue(all(m == 'GET' for m,p,b in self.api.calls))

    def test_owner_expiry_episode_and_target_identity_precede_mutations(self):
        self.api.deployment();params=self.grant(dict(pod="broken"));target=next(iter(self.repair.candidates(params)))
        with self.assertRaises(PermissionError):self.repair.grant(params["incident_id"],1,"other-click","other")
        self.api.objects["/api/v1/namespaces/example/pods/broken"]["metadata"]["uid"]="replacement-uid"
        with self.assertRaises(PermissionError):self.repair.execute(dict(params,target_id=target))
        with self.store.db() as db:db.execute("update production_repair_grants set expires=?",(time.time()-1,))
        with self.assertRaises(PermissionError):self.repair.execute(dict(params,target_id=next(iter(self.repair.candidates(params)))))
        self.assertFalse(any(m!="GET" for m,p,b in self.api.calls))

    def test_pod_repair_uses_uid_eviction_and_waits_for_ready_replacement(self):
        self.api.deployment();params=self.grant(dict(pod="broken"));target=next(iter(self.repair.candidates(params)))
        first=self.repair.execute(dict(params,target_id=target))
        self.assertEqual(first["state"],"evicting")
        result=self.repair.status(dict(params,operation_id=first["operation_id"]))
        self.assertEqual(result["state"],"succeeded");self.assertFalse(result["verified_incident_resolved"])
        self.assertTrue(result["result"]["ready"])
        again=self.repair.execute(dict(params,target_id=target))
        self.assertEqual(again["state"],"succeeded")
        writes=[(m,p,b) for m,p,b in self.api.calls if m!="GET"]
        self.assertEqual(len(writes),1);self.assertTrue(writes[0][1].endswith("/pods/broken/eviction"))

    def test_disruption_budget_refusal_has_no_force_fallback(self):
        self.api.deployment();self.api.pdb=True;params=self.grant(dict(pod="broken"))
        result=self.repair.execute(dict(params,target_id=next(iter(self.repair.candidates(params)))))
        self.assertEqual(result["state"],"blocked");self.assertEqual(result["result"]["http_status"],429)
        self.assertIn("/api/v1/namespaces/example/pods/broken",self.api.objects)

    def test_healthy_ephemeral_unmanaged_or_system_pods_are_not_targets(self):
        self.api.deployment();params=self.grant(dict(pod="broken"));pod=self.api.objects["/api/v1/namespaces/example/pods/broken"]
        pod["status"]["conditions"][0]["status"]="True";self.assertEqual(self.repair.candidates(params),{})
        pod["status"]["conditions"][0]["status"]="False";pod["spec"]["volumes"]=[dict(name="temporary",ephemeral={})]
        self.assertEqual(self.repair.candidates(params),{})
        pod["spec"].pop("volumes");pod["metadata"]["ownerReferences"]=[];self.assertEqual(self.repair.candidates(params),{})
        for namespace in DENIED_NAMESPACES:
            payload=alert();payload["groupLabels"]["namespace"]=namespace;payload["alerts"][0]["labels"].update(namespace=namespace,pod="broken")
            ident=self.incidents.accept("critical",payload);grant=self.repair.grant(ident,1,"test-"+namespace,"owner")
            self.config["production"]["remediation"]["pod_namespaces"].append(namespace)
            self.assertEqual(self.repair.candidates(dict(incident_id=ident,cycle=1,grant_id=grant)),{})

    def test_backup_retry_copies_template_and_only_retires_failures_after_success(self):
        self.api.backup();params=self.grant(dict(job_name="failed-backup"));target=next(iter(self.repair.candidates(params)))
        first=self.repair.execute(dict(params,target_id=target));self.assertEqual(first["state"],"waiting_backup")
        self.assertIn("/apis/batch/v1/namespaces/example/jobs/failed-backup",self.api.objects)
        retry_path="/apis/batch/v1/namespaces/example/jobs/"+first["result"]["job_name"]
        retry=self.api.objects[retry_path];self.assertEqual(retry["spec"]["template"]["spec"]["containers"][0]["command"],["backup"])
        retry["status"]=dict(succeeded=1,completionTime="2026-12-02T12:10:00Z",conditions=[dict(type="Complete",status="True")])
        result=self.repair.status(dict(params,operation_id=first["operation_id"]))
        self.assertEqual(result["state"],"succeeded");self.assertNotIn("/apis/batch/v1/namespaces/example/jobs/failed-backup",self.api.objects)
        deletes=[b for m,p,b in self.api.calls if m=="DELETE"]
        self.assertEqual(deletes[0]["propagationPolicy"],"Orphan");self.assertEqual(deletes[0]["preconditions"],dict(uid="failed-uid",resourceVersion="1"))

    def test_failed_retry_keeps_original_failed_job(self):
        self.api.backup();params=self.grant(dict(job_name="failed-backup"));first=self.repair.execute(dict(params,target_id=next(iter(self.repair.candidates(params)))))
        retry=self.api.objects["/apis/batch/v1/namespaces/example/jobs/"+first["result"]["job_name"]]
        retry["status"]=dict(failed=1,conditions=[dict(type="Failed",status="True")])
        self.assertEqual(self.repair.status(dict(params,operation_id=first["operation_id"]))["state"],"failed")
        self.assertIn("/apis/batch/v1/namespaces/example/jobs/failed-backup",self.api.objects)
        self.assertFalse(any(m=="DELETE" for m,p,b in self.api.calls))

    def test_active_backup_is_observed_without_parallel_job(self):
        self.api.backup();active=copy.deepcopy(self.api.objects["/apis/batch/v1/namespaces/example/jobs/failed-backup"])
        active["metadata"].update(name="already-running",uid="active-uid");active["status"]=dict(active=1)
        self.api.objects["/apis/batch/v1/namespaces/example/jobs/already-running"]=active
        params=self.grant(dict(job_name="failed-backup"));result=self.repair.execute(dict(params,target_id=next(iter(self.repair.candidates(params)))))
        self.assertEqual(result["result"]["job_name"],"already-running")
        self.assertFalse(any(m=="POST" for m,p,b in self.api.calls))

    def test_suspended_or_unapproved_backup_cannot_be_retried(self):
        self.api.backup();params=self.grant(dict(job_name="failed-backup"));cron=self.api.objects["/apis/batch/v1/namespaces/example/cronjobs/backup"]
        cron["spec"]["suspend"]=True;self.assertEqual(self.repair.candidates(params),{})
        cron["spec"]["suspend"]=False;self.config["production"]["remediation"]["backup_cronjobs"]["example"]=[]
        self.assertEqual(self.repair.candidates(params),{})

    def test_short_lived_execution_identity_uses_pod_bound_issuer_and_is_cached(self):
        directory=Path(self.temp.name)/"identity";directory.mkdir()
        claims=base64.urlsafe_b64encode(json.dumps(dict(aud=["TEST_ONLY_AUDIENCE"], sub="system:serviceaccount:hermes:hermes-agent", **{"kubernetes.io":dict(namespace="hermes",pod=dict(name="test-pod",uid="test-pod-uid"))})).encode()).decode().rstrip("=")
        (directory/"token").write_text("TEST_ONLY."+claims+".NOT_A_REAL_SIGNATURE")
        client=KubeClient("https://example.invalid",str(directory))
        expiry=(datetime.now(timezone.utc)+timedelta(seconds=900)).isoformat()
        client._request=Mock(side_effect=[dict(status=dict(token="TEST_ONLY_EXECUTION_CREDENTIAL",expirationTimestamp=expiry)),{},{}])
        with patch.dict(os.environ,dict(POD_UID="test-pod-uid",POD_NAME="test-pod",POD_NAMESPACE="hermes")):
            client.request("GET","/test");client.request("GET","/test")
        issue=client._request.call_args_list[0]
        self.assertTrue(issue.args[1].endswith("/serviceaccounts/hermes-remediator/token"))
        self.assertNotIn("boundObjectRef",issue.args[2]["spec"])
        self.assertEqual(issue.args[2]["spec"]["expirationSeconds"],900)
        self.assertEqual(client._request.call_count,3)

    def test_execution_identity_rejects_a_different_issuer_pod(self):
        directory=Path(self.temp.name)/"wrong-identity";directory.mkdir()
        claims=base64.urlsafe_b64encode(json.dumps(dict(aud=["TEST_ONLY"],sub="system:serviceaccount:hermes:hermes-agent", **{"kubernetes.io":dict(namespace="hermes",pod=dict(name="old-pod",uid="old-uid"))})).encode()).decode().rstrip("=")
        (directory/"token").write_text("TEST_ONLY."+claims+".NOT_A_REAL_SIGNATURE")
        client=KubeClient("https://example.invalid",str(directory));client._request=Mock()
        with patch.dict(os.environ,dict(POD_UID="current-uid",POD_NAME="current-pod",POD_NAMESPACE="hermes")):
            with self.assertRaises(PermissionError):client.request("GET","/test")
        client._request.assert_not_called()

    def test_owner_grant_freezes_alert_members_and_limits_actions(self):
        payload=alert();payload["alerts"]=[]
        for i in range(4):
            self.api.deployment("broken"+str(i),"app"+str(i))
            row=alert()["alerts"][0];row["labels"].update(namespace="example",pod="broken"+str(i));row["fingerprint"]=str(i)
            payload["alerts"].append(row)
        ident=self.incidents.accept("critical",payload);grant=self.repair.grant(ident,1,"bounded-click","owner")
        params=dict(incident_id=ident,cycle=1,grant_id=grant)
        targets=list(self.repair.candidates(params))
        extra=copy.deepcopy(payload["alerts"][0]);extra["labels"]["pod"]="other";extra["fingerprint"]="other"
        self.api.deployment("other","other");payload["alerts"].append(extra);self.incidents.accept("critical",payload)
        self.assertEqual(len(self.repair.candidates(params)),4)
        for target in targets[:3]:self.repair.execute(dict(params,target_id=target))
        with self.assertRaises(PermissionError):self.repair.execute(dict(params,target_id=targets[3]))
        self.assertEqual(sum(m=="POST" for m,p,b in self.api.calls),3)

    def test_lost_backup_ack_recovers_same_job_without_repeating_creation(self):
        self.api.backup();params=self.grant(dict(job_name="failed-backup"));target=next(iter(self.repair.candidates(params)))
        original=self.api.request
        def lost(method,path,body=None):
            result=original(method,path,body)
            if method=="POST" and path.endswith("/jobs"):raise TimeoutError("TEST_ONLY lost acknowledgement")
            return result
        self.api.request=lost
        with self.assertRaises(TimeoutError):self.repair.execute(dict(params,target_id=target))
        self.api.request=original
        result=self.repair.execute(dict(params,target_id=target))
        self.assertEqual(result["state"],"waiting_backup")
        self.assertEqual(sum(m=="POST" for m,p,b in self.api.calls),1)

    def test_expired_grant_does_not_clean_old_job_after_backup_completion(self):
        self.api.backup();params=self.grant(dict(job_name="failed-backup"));first=self.repair.execute(dict(params,target_id=next(iter(self.repair.candidates(params)))))
        retry=self.api.objects["/apis/batch/v1/namespaces/example/jobs/"+first["result"]["job_name"]]
        retry["status"]=dict(succeeded=1,conditions=[dict(type="Complete",status="True")])
        with self.store.db() as db:db.execute("update production_repair_grants set expires=?",(time.time()-1,))
        result=self.repair.status(dict(params,operation_id=first["operation_id"]))
        self.assertEqual(result["state"],"blocked")
        self.assertFalse(any(m=="DELETE" for m,p,b in self.api.calls))


if __name__=="__main__":unittest.main()
