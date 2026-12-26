import json
from pathlib import Path
import runpy
import tempfile
import unittest
import uuid
import yaml

intent=runpy.run_path(str(Path(__file__).resolve().parents[1]/'lobby-instance-intent.py'))['intent']

class LobbyIntentTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.production=self.root/'apps/workloads/gaas/production';self.rooms=self.production/'rooms';self.rooms.mkdir(parents=True);system=self.production/'system';system.mkdir();(system/'kustomization.yaml').write_text('resources: []\n')
  (self.rooms/'kustomization.yaml').write_text('apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources: []\n')
  self.profile={'enabled':True,'dnsZone':'play.lab.bingo','versions':['test-release'],'nodeStart':31000,'nodeEnd':31999,'publicStart':20000,'targetIP':'192.0.2.10','worldRepositoryBase':'s3:https://EXAMPLE.invalid/test-only/lobby'}
  self.profile_path=self.production/'lobby-profile.json';self.profile_path.write_text(json.dumps(self.profile))
  self.id=str(uuid.uuid4());self.request=str(uuid.uuid4());self.values={'instance_id':self.id,'request_id':self.request,'action':'create','owner_id':str(uuid.uuid4()),'name':'Owned instance','hostname':'s-'+self.id.replace('-','')+'.play.lab.bingo','version':'test-release','node_game':'31000'}
  self.path=self.rooms/('i-'+self.id.replace('-','')+'.yaml')
 def test_create_suspend_and_replay_preserve_identity(self):
  intent(self.root,self.values);first=json.loads(self.path.read_text());reader=list(yaml.safe_load_all((self.production/'system/lobby-instance-reader.yaml').read_text()))[0];self.assertEqual(reader['rules'][-1]['resourceNames'],['lobby-connection-'+self.id.replace('-','')]);self.assertEqual(first['spec']['world']['bootstrap'],'New');self.assertEqual(first['metadata']['labels']['lobby.bingo/owner-id'],self.values['owner_id']);self.assertEqual(first['spec']['network']['nodePorts'],{'game':31000,'direct':31001});self.assertEqual(first['spec']['network']['publicPorts'],{'game':20000,'direct':20001})
  intent(self.root,dict(self.values,action='suspend',request_id=str(uuid.uuid4())));intent(self.root,self.values)
  current=json.loads(self.path.read_text());self.assertEqual(current['spec']['state'],'Suspended');self.assertEqual(current['spec']['world']['repository'],first['spec']['world']['repository']);self.assertEqual(yaml.safe_load((self.rooms/'kustomization.yaml').read_text())['resources'],[self.path.name])
 def test_unapproved_ports_names_and_path_traversal_are_rejected(self):
  for key,value in [('instance_id','../escape'),('hostname','another.play.lab.bingo'),('node_game','30261'),('version','unapproved')]:
   with self.subTest(key=key),self.assertRaises(ValueError):intent(self.root,dict(self.values,**{key:value}))
  self.assertFalse(self.path.exists())
 def test_colliding_ports_do_not_change_existing_world(self):
  intent(self.root,self.values);before=self.path.read_bytes();other=str(uuid.uuid4())
  with self.assertRaises(ValueError):intent(self.root,dict(self.values,instance_id=other,hostname='s-'+other.replace('-','')+'.play.lab.bingo'))
  self.assertEqual(self.path.read_bytes(),before)
 def test_disabled_creation_does_not_write_an_intent(self):
  self.profile['enabled']=False;self.profile_path.write_text(json.dumps(self.profile))
  with self.assertRaises(ValueError):intent(self.root,self.values)
  self.assertFalse(self.path.exists())
 def test_foreign_manifest_and_new_request_cannot_be_adopted(self):
  intent(self.root,self.values)
  with self.assertRaises(ValueError):intent(self.root,dict(self.values,request_id=str(uuid.uuid4())))
  obj=json.loads(self.path.read_text());obj['metadata']['namespace']='unrelated';self.path.write_text(json.dumps(obj))
  with self.assertRaises(ValueError):intent(self.root,dict(self.values,action='start'))

 def test_delete_is_owner_bound_and_keeps_an_idempotent_nonreactivatable_tombstone(self):
  intent(self.root,self.values);uid=str(uuid.uuid4());request=str(uuid.uuid4());deletion=dict(self.values,action='delete',request_id=request,room_uid=uid)
  with self.assertRaises(ValueError):intent(self.root,dict(deletion,owner_id=str(uuid.uuid4())))
  intent(self.root,deletion);before=self.path.read_bytes();intent(self.root,deletion);self.assertEqual(self.path.read_bytes(),before)
  current=json.loads(before);self.assertEqual(current['spec']['state'],'Suspended');self.assertEqual(current['metadata']['annotations']['lobby.bingo/delete-room-uid'],uid)
  for action in ['start','suspend','create','authorize','establish']:
   with self.assertRaises(ValueError):intent(self.root,dict(self.values,action=action,request_id=str(uuid.uuid4())))
  reader=list(yaml.safe_load_all((self.production/'system/lobby-instance-reader.yaml').read_text()))[0]
  self.assertFalse(any('secrets' in r['resources'] for r in reader['rules']),'No instance names must never mean unrestricted Secret access')

 def test_new_protocol_uses_scoped_child_intents_without_changing_parent_request_or_state(self):
  self.profile.update(recoveryVersions=['test-release'],ephemeralVersions=['test-release']);self.profile_path.write_text(json.dumps(self.profile));intent(self.root,self.values)
  obj=json.loads(self.path.read_text());self.assertEqual(obj['spec']['world']['bootstrapProtocol'],1);self.assertEqual(obj['spec']['world']['workloadPolicy'],'Ephemeral')
  uid=str(uuid.uuid4());child=dict(self.values,action='authorize',request_id=str(uuid.uuid4()),parent_request=self.request,room_uid=uid)
  intent(self.root,child);intent(self.root,dict(child,action='establish',request_id=str(uuid.uuid4())))
  obj=json.loads(self.path.read_text());annotations=obj['metadata']['annotations'];self.assertEqual(annotations['lobby.bingo/last-request'],self.request);self.assertEqual(annotations['lobby.bingo/world-established'],self.request);self.assertEqual(obj['spec']['state'],'Running')
  with self.assertRaises(ValueError):intent(self.root,dict(child,room_uid=str(uuid.uuid4())))
  with self.assertRaises(ValueError):intent(self.root,dict(child,parent_request=str(uuid.uuid4())))
  intent(self.root,dict(self.values,action='suspend',request_id=str(uuid.uuid4())))
  with self.assertRaises(ValueError):intent(self.root,child)

if __name__=='__main__':unittest.main()
