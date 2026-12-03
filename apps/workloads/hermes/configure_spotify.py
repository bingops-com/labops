#!/usr/bin/env python3
"""Map the one-time Spotify authorization bundle by Bitwarden UUID only."""
import argparse
import uuid
from pathlib import Path
import yaml
from configure import IndentedDumper,atomic_write
ROOT=Path(__file__).resolve().parent


def configure(ident,overlay=ROOT/'clusters/labprod'):
    ident=str(uuid.UUID(ident))
    template=yaml.safe_load((overlay/'production-secrets.yaml').read_text())
    template['metadata']['name']='hermes-spotify';template['spec']['secretName']='hermes-spotify'
    template['spec']['map']=[dict(bwSecretId=ident,secretKeyName='HERMES_SPOTIFY_CREDENTIALS')]
    atomic_write(overlay/'spotify-secret.yaml',yaml.dump(template,Dumper=IndentedDumper,sort_keys=False,explicit_start=True))
    path=overlay/'kustomization.yaml';data=yaml.safe_load(path.read_text())
    if 'spotify-secret.yaml' not in data['resources']:data['resources'].append('spotify-secret.yaml')
    atomic_write(path,yaml.dump(data,Dumper=IndentedDumper,sort_keys=False,allow_unicode=True,explicit_start=True))
    path=overlay/'values.yaml';data=yaml.safe_load(path.read_text())
    data.setdefault('podAnnotations',{})['labops.bingops.com/spotify-credential-revision']=ident
    atomic_write(path,yaml.dump(data,Dumper=IndentedDumper,sort_keys=False,allow_unicode=True,explicit_start=True))
    print('Spotify Bitwarden mapping prepared by UUID only. No credential read or external change.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--credentials-id',required=True)
    configure(parser.parse_args().credentials_id)
