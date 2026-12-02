#!/usr/bin/env python3
"""Map dedicated Actions credentials by Bitwarden UUID only. Never read credentials."""
import argparse
import uuid
from pathlib import Path
import yaml
from configure import IndentedDumper,atomic_write
ROOT=Path(__file__).resolve().parent


def configure(args,overlay=ROOT/'clusters/labprod'):
    if args.token_id:
        ident=str(uuid.UUID(args.token_id));key='HERMES_GITHUB_ACTIONS_TOKEN'
    else:
        ident=str(uuid.UUID(args.private_key_id));key='HERMES_GITHUB_APP_PRIVATE_KEY'
        if not str(args.app_id).isdecimal() or not str(args.installation_id).isdecimal():raise ValueError('Numeric App and installation identifiers required')
    template=yaml.safe_load((overlay/'production-secrets.yaml').read_text())
    template['metadata']['name']='hermes-github-updates';template['spec']['secretName']='hermes-github-updates'
    template['spec']['map']=[dict(bwSecretId=ident,secretKeyName=key)]
    atomic_write(overlay/'software-updates-secret.yaml',yaml.dump(template,Dumper=IndentedDumper,sort_keys=False,explicit_start=True))
    path=overlay/'kustomization.yaml';data=yaml.safe_load(path.read_text())
    if 'software-updates-secret.yaml' not in data['resources']:data['resources'].append('software-updates-secret.yaml')
    atomic_write(path,yaml.dump(data,Dumper=IndentedDumper,sort_keys=False,allow_unicode=True,explicit_start=True))
    path=overlay/'briefings.yaml';data=yaml.safe_load(path.read_text());policy=data.setdefault('software_updates',{})
    policy.pop('app_id',None);policy.pop('installation_id',None)
    if not args.token_id:policy.update(app_id=str(args.app_id),installation_id=str(args.installation_id))
    atomic_write(path,yaml.dump(data,Dumper=IndentedDumper,sort_keys=False,allow_unicode=True,explicit_start=True))
    path=overlay/'values.yaml';data=yaml.safe_load(path.read_text())
    data.setdefault('podAnnotations',{})['labops.bingops.com/software-update-credential-revision']=ident
    atomic_write(path,yaml.dump(data,Dumper=IndentedDumper,sort_keys=False,allow_unicode=True,explicit_start=True))
    print('Dedicated GitHub credential mapping prepared by UUID only; commit/deployment still required.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--token-id');group.add_argument('--private-key-id')
    parser.add_argument('--app-id');parser.add_argument('--installation-id')
    configure(parser.parse_args())
