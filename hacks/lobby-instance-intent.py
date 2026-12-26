#!/usr/bin/env python3
"""Typed Lobby Git intent. No cloud/Kubernetes access or member-supplied YAML."""
import json
import os
from pathlib import Path
import re
import yaml

ROOT=Path(__file__).resolve().parents[1]
UUID=re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')

def identifier(value):
 if not isinstance(value,str) or not UUID.fullmatch(value):raise ValueError('Invalid UUID')
 return value

def intent(root,values):
 instance=identifier(values['instance_id']);request=identifier(values['request_id']);action=values['action']
 if action not in {'create','start','suspend','delete','authorize','establish'}:raise ValueError('Unsupported action')
 rooms=root/'apps/workloads/gaas/production/rooms';name='i-'+instance.replace('-','');path=rooms/(name+'.yaml')
 if path.is_symlink() or path.resolve().parent!=rooms.resolve():raise ValueError('Unexpected manifest path')
 profile=json.loads((root/'apps/workloads/gaas/production/lobby-profile.json').read_text())
 if not profile.get('enabled') and action not in {'suspend','delete'}:raise ValueError('Lobby provisioning is not activated; prerequisites must be verified first')
 creation_replay=False
 if path.exists():
  obj=yaml.safe_load(path.read_text())
  if (obj.get('apiVersion')!='gaming.bingops.com/v1alpha1' or obj.get('kind')!='GameRoom' or obj.get('metadata',{}).get('name')!=name or obj['metadata'].get('namespace')!='gaming' or obj['metadata'].get('labels',{}).get('lobby.bingo/instance-id')!=instance or obj.get('spec',{}).get('world',{}).get('id')!=name or obj['spec'].get('game')!='project-zomboid' or obj['spec'].get('gatewayRef')!='shared'):
   raise ValueError('Existing manifest is outside the instance scope')
  deletion=obj['metadata'].get('annotations',{}).get('lobby.bingo/delete-request')
  if deletion and (action!='delete' or deletion!=request or obj['metadata']['annotations'].get('lobby.bingo/delete-room-uid')!=values.get('room_uid')):
   raise ValueError('A deletion tombstone cannot be reactivated or adopted')
  if action=='delete':
   uid=identifier(values.get('room_uid'));identifier(values.get('owner_id'))
   if obj['metadata']['labels'].get('lobby.bingo/owner-id')!=values['owner_id'] or obj['spec']['world']['repository']!=profile['worldRepositoryBase'].rstrip('/')+'/'+instance+'/world':raise ValueError('Deletion ownership or data scope mismatch')
   obj['metadata'].setdefault('annotations',{}).update({'lobby.bingo/delete-request':request,'lobby.bingo/delete-room-uid':uid})
  if action in {'authorize','establish'}:
   uid=identifier(values.get('room_uid'));parent=identifier(values.get('parent_request'));identifier(values.get('owner_id'))
   annotations=obj['metadata'].setdefault('annotations',{})
   if obj['spec']['state']!='Running' or annotations.get('lobby.bingo/last-request')!=parent or obj['metadata']['labels'].get('lobby.bingo/owner-id')!=values['owner_id'] or annotations.get('lobby.bingo/provision-request')!=parent or obj['spec']['world'].get('bootstrapProtocol')!=1:raise ValueError('Bootstrap authorization is outside its creation scope')
   if annotations.get('lobby.bingo/bootstrap-room-uid') not in (None,uid):raise ValueError('Creation authorization cannot move to another resource incarnation')
   if action=='authorize':annotations['lobby.bingo/bootstrap-room-uid']=uid
   else:
    if annotations.get('lobby.bingo/bootstrap-room-uid')!=uid or annotations.get('lobby.bingo/world-established') not in (None,parent):raise ValueError('World establishment is not authorized')
    annotations['lobby.bingo/world-established']=parent
  if action=='create':
   if obj['metadata'].get('annotations',{}).get('lobby.bingo/provision-request')!=request:raise ValueError('Existing instance has a different creation request')
   creation_replay=True
 else:
  if action!='create':raise ValueError('Instance does not exist')
  owner=identifier(values['owner_id']);hostname='s-'+instance.replace('-','')+'.'+profile['dnsZone']
  if values['hostname']!=hostname or values['version'] not in profile['versions']:raise ValueError('Unapproved hostname or version')
  title=values['name'].strip()
  if not 1<=len(title)<=80 or any(ord(c)<32 for c in title):raise ValueError('Invalid instance name')
  ports={key:int(values[key]) for key in ('node_game','node_direct','public_game','public_direct')}
  if (not profile['nodeStart']<=ports['node_game']<profile['nodeEnd'] or ports['node_direct']!=ports['node_game']+1 or (ports['node_game']-profile['nodeStart'])%2 or ports['public_game']!=profile['publicStart']+ports['node_game']-profile['nodeStart'] or ports['public_direct']!=ports['public_game']+1):raise ValueError('Unapproved port allocation')
  for existing in rooms.glob('i-*.yaml'):
   other=yaml.safe_load(existing.read_text());network=other.get('spec',{}).get('network',{})
   # The application retains port reservations until an observed purge receipt.
   # Tombstones never recreate Services; physical Service allocation also refuses
   # a premature collision before any new StatefulSet is created.
   if other.get('metadata',{}).get('annotations',{}).get('lobby.bingo/delete-request'):continue
   if set(network.get('nodePorts',{}).values())&{ports['node_game'],ports['node_direct']} or set(network.get('publicPorts',{}).values())&{ports['public_game'],ports['public_direct']}:raise ValueError('Ports already belong to another instance')
  obj={'apiVersion':'gaming.bingops.com/v1alpha1','kind':'GameRoom','metadata':{'name':name,'namespace':'gaming','labels':{'app.kubernetes.io/managed-by':'lobby','lobby.bingo/instance-id':instance,'lobby.bingo/owner-id':owner},'annotations':{'lobby.bingo/display-name':title,'lobby.bingo/provision-request':request}},'spec':{'game':'project-zomboid','version':values['version'],'state':'Running','gatewayRef':'shared','world':{'id':name,'serverName':name,'bootstrap':'New','workloadPolicy':'Ephemeral' if values['version'] in profile.get('ephemeralVersions',[]) else 'Retain','repository':profile['worldRepositoryBase'].rstrip('/')+'/'+instance+'/world','credentialsSecretRef':'lobby-world-'+instance.replace('-','')},'serverCredentialsSecretRef':'lobby-game-'+instance.replace('-',''),'network':{'targetIP':profile['targetIP'],'nodePorts':{'game':ports['node_game'],'direct':ports['node_direct']},'publicPorts':{'game':ports['public_game'],'direct':ports['public_direct']},'hostname':hostname}}}
  if values['version'] in profile.get('recoveryVersions',[]):obj['spec']['world']['bootstrapProtocol']=1
 if not creation_replay and action not in {'authorize','establish'}:
  obj['spec']['state']='Suspended' if action in {'suspend','delete'} else 'Running'
  obj['metadata'].setdefault('annotations',{})['lobby.bingo/last-request']=request
 overlay=rooms/'kustomization.yaml'
 if overlay.is_symlink():raise ValueError('Unexpected overlay link')
 kustomization=yaml.safe_load(overlay.read_text());resources=kustomization.setdefault('resources',[])
 if path.name not in resources:resources.append(path.name)
 path.write_text(json.dumps(obj,indent=2)+'\n');overlay.write_text(yaml.safe_dump(kustomization,sort_keys=False))
 # The application reads game passwords only; it never reads cloud/world keys.
 system=root/'apps/workloads/gaas/production/system'
 reader=system/'lobby-instance-reader.yaml'
 if reader.is_symlink():raise ValueError('Unexpected reader-policy link')
 names=[]
 for manifest in rooms.glob('i-*.yaml'):
  item=yaml.safe_load(manifest.read_text());value=item.get('metadata',{}).get('labels',{}).get('lobby.bingo/instance-id')
  if value and UUID.fullmatch(value) and item['metadata'].get('namespace')=='gaming' and not item['metadata'].get('annotations',{}).get('lobby.bingo/delete-request'):names.append('lobby-connection-'+value.replace('-',''))
 role={'apiVersion':'rbac.authorization.k8s.io/v1','kind':'Role','metadata':{'name':'lobby-instance-observer','namespace':'gaming'},'rules':[{'apiGroups':[''],'resources':['configmaps'],'resourceNames':['lobby-provisioning-capabilities'],'verbs':['get']},{'apiGroups':['gaming.bingops.com'],'resources':['gamerooms'],'verbs':['get']},{'apiGroups':[''],'resources':['secrets'],'resourceNames':sorted(names),'verbs':['get']}]}
 if not names:role['rules'].pop()  # Never turn an empty allowlist into unrestricted secret access.
 binding={'apiVersion':'rbac.authorization.k8s.io/v1','kind':'RoleBinding','metadata':{'name':'lobby-instance-observer','namespace':'gaming'},'roleRef':{'apiGroup':'rbac.authorization.k8s.io','kind':'Role','name':'lobby-instance-observer'},'subjects':[{'kind':'ServiceAccount','name':'gamingroom','namespace':'gamingroom'}]}
 reader.write_text(yaml.safe_dump_all([role,binding],sort_keys=False))
 system_overlay=system/'kustomization.yaml'
 if system_overlay.is_symlink():raise ValueError('Unexpected system-overlay link')
 system_config=yaml.safe_load(system_overlay.read_text())
 system_resources=system_config.setdefault('resources',[])
 if reader.name not in system_resources:system_resources.append(reader.name)
 system_overlay.write_text(yaml.safe_dump(system_config,sort_keys=False))
 return [path.relative_to(root).as_posix(),overlay.relative_to(root).as_posix(),reader.relative_to(root).as_posix(),system_overlay.relative_to(root).as_posix()]


if __name__=='__main__':
 keys=('instance_id','request_id','action','room_uid','parent_request','owner_id','name','hostname','version','node_game','node_direct','public_game','public_direct')
 try:changed=intent(ROOT,{key:os.environ.get('LOBBY_'+key.upper(),'') for key in keys})
 except (ValueError,KeyError,OSError,yaml.YAMLError):raise SystemExit('Lobby intent rejected; no infrastructure operation performed')
 print('\n'.join(changed))
