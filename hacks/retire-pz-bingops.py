#!/usr/bin/env python3
"""Explicit retirement of the historical pz-bingops world; default is read-only.

User requested destruction of this instance and its saves on 2026-11-28.
No credentials, provider state or raw subprocess diagnostics are printed.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
ROOM_UID = '46088baf-1790-4293-8c21-5adfd2b058dd'
REPOSITORY = 's3:https://4d31056d6b4bf143606ff3ca757e0b8c.r2.cloudflarestorage.com/bingops-pz-labprod/server'
VOLUMES = [('gaming', 'gaas-world-pz-bingops-34c51677', 'pvc-3336dba7-f780-4adf-b7c9-46fa1155c586'), ('pz-server', 'pz-server-pz-server-data', 'pvc-95cc3039-af28-458c-9b9c-8f30cecd0cf5')]
KUBE = ['kubectl', '--context', 'labprod']


def run(args, *, env=None, payload=None, allow_missing=False):
    p = subprocess.run(args, input=json.dumps(payload) if payload is not None else None,
                       capture_output=True, text=True, env=env, cwd=ROOT)
    if p.returncode:
        if allow_missing and 'NotFound' in p.stderr:
            return None
        raise RuntimeError('Command failed: ' + Path(args[0]).name + ' (exit ' + str(p.returncode) + '); private diagnostics withheld')
    return p.stdout


def get(kind, name=None, namespace='gaming', missing=False):
    value = run(KUBE + ['-n', namespace, 'get', kind] + ([name] if name else []) + ['-o', 'json'], allow_missing=missing)
    return json.loads(value) if value is not None else None


def remove(kind, name, namespace, expected_uid=None):
    obj = get(kind, name, namespace, missing=True)
    if obj is None:
        return
    uid = obj['metadata']['uid']
    if expected_uid and uid != expected_uid:
        raise RuntimeError('Target UID changed; refusing deletion')
    api = ('/apis/gaming.bingops.com/v1alpha1/namespaces/' + namespace + '/gamerooms/' + name
           if kind == 'gameroom' else '/api/v1/namespaces/' + namespace + '/persistentvolumeclaims/' + name)
    run(KUBE + ['delete', '--raw', api, '-f', '-'], payload={'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': uid}, 'propagationPolicy': 'Background'})


def repository_env():
    secret = get('secret', 'pz-r2-credentials')
    env = os.environ.copy()
    for key in ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'RESTIC_PASSWORD']:
        env[key] = base64.b64decode(secret['data'][key]).decode()
    env.update(RESTIC_REPOSITORY=REPOSITORY, AWS_DEFAULT_REGION='auto')
    return env


def snapshots(env):
    return json.loads(run(['restic', '--no-cache', 'snapshots', '--json'], env=env))


def check_sources():
    # GitOps publication is a required guard; local file removal is insufficient.
    run(['git', 'fetch', 'origin', 'master'])
    for path in ['apps/workloads/gaas/production/rooms/pz-bingops.yaml', 'apps/workloads/gaas/production/system/world-pvc.yaml', '.github/workflows/game-room-state.yml']:
        p = subprocess.run(['git', 'cat-file', '-e', 'origin/master:' + path], cwd=ROOT, capture_output=True)
        if p.returncode == 0:
            raise RuntimeError('Retirement is not published: ' + path)
    legacy = get('application', 'pz-server-labprod', 'argocd-system')
    if any(s.get('path') == 'charts/pz-server' for s in legacy['spec'].get('sources', [])):
        raise RuntimeError('Argo CD still owns the legacy Helm workload')
    rooms = get('application', 'gaming-rooms', 'argocd-system')
    revision = run(['git', 'rev-parse', 'origin/master']).strip()
    if rooms.get('status', {}).get('sync', {}).get('revision') != revision:
        raise RuntimeError('Argo CD has not compared the published retirement revision')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--confirm', choices=['delete-pz-bingops-and-all-its-world-backups'])
    args = parser.parse_args()
    if args.apply and args.confirm != 'delete-pz-bingops-and-all-its-world-backups':
        raise RuntimeError('Explicit retirement target confirmation is required')
    room = get('gameroom', 'pz-bingops', missing=True)
    if room:
        if room['metadata']['uid'] != ROOM_UID or room['spec']['world']['repository'] != REPOSITORY:
            raise RuntimeError('Room identity/repository changed; refusing retirement')
        if not room['metadata'].get('deletionTimestamp') and (room['spec']['state'] != 'Suspended' or room.get('status', {}).get('phase') != 'Suspended' or room.get('status', {}).get('gatewayPhase') != 'Released'):
            raise RuntimeError('Room must already be stopped with gateway released')
    for r in get('gamerooms')['items']:
        if r['metadata']['name'] != 'pz-bingops' and r['spec'].get('world', {}).get('repository') == REPOSITORY:
            raise RuntimeError('Another room consumes this backup repository')
    env = repository_env()
    entries = snapshots(env)
    print(json.dumps({'mode': 'apply' if args.apply else 'audit', 'target': 'gaming/pz-bingops', 'roomPresent': room is not None, 'worldBackups': len(entries), 'snapshotHosts': sorted({s.get('hostname', '') for s in entries}), 'snapshotTags': sorted({t for s in entries for t in s.get('tags', [])}), 'volumeTargets': [ns + '/' + name for ns, name, _ in VOLUMES], 'otherRepositoriesExcluded': True}))
    if not args.apply:
        return
    check_sources()
    # Let the operator finish its world-preservation finalizer. Purge happens after.
    remove('gameroom', 'pz-bingops', 'gaming', ROOM_UID)
    deadline = time.monotonic() + 1200
    while get('gameroom', 'pz-bingops', missing=True) is not None:
        if time.monotonic() > deadline:
            raise RuntimeError('Finalizer has not completed; PVCs and backups preserved')
        time.sleep(2)
    for ns, name, volume in VOLUMES:
        pvc = get('pvc', name, ns, missing=True)
        if pvc:
            if pvc['spec'].get('volumeName') != volume:
                raise RuntimeError('PVC binding changed; refusing deletion')
            for pod in get('pods', namespace=ns)['items']:
                if pod.get('status', {}).get('phase') not in ['Succeeded', 'Failed'] and any(v.get('persistentVolumeClaim', {}).get('claimName') == name for v in pod['spec'].get('volumes', [])):
                    raise RuntimeError('A live pod still references the retired world volume')
            remove('pvc', name, ns, pvc['metadata']['uid'])
    # Fresh inventory includes the operator finalizer's last snapshot.
    entries = snapshots(env)
    if entries:
        ids = [s['id'] for s in entries]
        if any(len(value) != 64 or any(c not in '0123456789abcdef' for c in value) for value in ids):
            raise RuntimeError('Invalid Restic snapshot identity')
        run(['restic', '--no-cache', 'forget', '--prune', *ids], env=env)
    else:
        run(['restic', '--no-cache', 'prune'], env=env)
    if snapshots(env):
        raise RuntimeError('World backup repository is not empty')
    print(json.dumps({'target': 'pz-bingops', 'roomDeleted': True, 'worldBackupsRemaining': 0, 'resticDataPruned': True, 'otherRepositoriesModified': False}))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, KeyError, ValueError, OSError) as error:
        # Error strings from our guards contain no subprocess output/secret data.
        raise SystemExit(str(error))
