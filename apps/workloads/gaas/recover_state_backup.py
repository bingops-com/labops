#!/usr/bin/env python3
"""Inspect or explicitly unlock stale locks in the declared GAAS state repository.

Credentials stay in subprocess environments and temporary cache is removed.
No state, world, snapshot, key, credential or volume is deleted/restored.
"""
import argparse
import base64
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parent


def kube(*args):
    result=subprocess.run(['kubectl','--context','labprod',*args],capture_output=True,check=True)
    return json.loads(result.stdout)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--unlock',action='store_true',help='Remove only stale locks after an idle check; requires operator authorization')
    args=parser.parse_args()
    cron=yaml.safe_load((ROOT/'production/system/state-backup.yaml').read_text())
    container=cron['spec']['jobTemplate']['spec']['template']['spec']['containers'][0]
    declared={v['name']:v['value'] for v in container['env']}
    repository=declared['RESTIC_REPOSITORY']
    if not repository.endswith('/gaas-production-state-backups'):
        raise ValueError('Unexpected recovery repository')
    secret_name=container['envFrom'][0]['secretRef']['name']
    credentials=kube('-n','gaming','get','secret',secret_name,'-o','json')
    env=os.environ.copy()
    for key,value in credentials.get('data',{}).items():env[key]=base64.b64decode(value).decode()
    env.update(declared)
    with tempfile.TemporaryDirectory(prefix='gaas-state-recovery-') as cache:
        env['RESTIC_CACHE_DIR']=cache
        def restic(*arguments):
            result=subprocess.run(['restic','--no-lock',*arguments],env=env,capture_output=True,text=True,timeout=60)
            if result.returncode:raise RuntimeError('Restic operation failed; response suppressed')
            return result.stdout
        restic('cat','config')
        def locks():
            ids=restic('list','locks').splitlines()
            ids=[s.strip() for s in ids if len(s.strip())==64 and all(c in '0123456789abcdef' for c in s.strip())]
            return [json.loads(restic('cat','lock',ident)) for ident in ids]
        found=locks()
        times=[datetime.fromisoformat(x['time'].replace('Z','+00:00')) for x in found]
        stale=all((datetime.now(timezone.utc)-stamp).total_seconds()>1800 for stamp in times)
        receipt={'repository':'gaas-production-state-backups','locks_before':len(found),'all_locks_older_than_30_minutes':stale}
        if args.unlock:
            if not stale:raise RuntimeError('Fresh lock present; unlock refused')
            jobs=kube('-n','gaming','get','jobs','-o','json')['items']
            if any(j.get('status',{}).get('active') for j in jobs):raise RuntimeError('Active gaming Job; unlock refused')
            pods=kube('-n','gaming','get','pods','-o','json')['items']
            if any(p.get('status',{}).get('phase') in {'Running','Pending'} and any(
                v.get('name')=='RESTIC_REPOSITORY' and v.get('value')==repository
                for c in p['spec']['containers'] for v in c.get('env',[])) for p in pods):
                raise RuntimeError('Live state repository client; unlock refused')
            if found:restic('unlock')  # No --remove-all, no forced unlocking or pruning.
            receipt.update(locks_after=len(locks()),unlock_requested=True)
            if receipt['locks_after']:raise RuntimeError('Lock remains; no retry authorized by this helper')
        print(json.dumps(receipt))


if __name__=='__main__':
    try:main()
    except Exception as error:
        print(json.dumps({'ok':False,'error_type':type(error).__name__,'detail':'Recovery stopped; credentials and command output suppressed'}))
        raise SystemExit(1)
