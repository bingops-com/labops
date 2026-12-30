#!/usr/bin/env python3
"""Migrate an existing GameRoom backup to the chart's scoped R2 session-token ref.

The controller creates generated CronJobs without rewriting their existing
specifications. Fresh worlds use the corrected chart; this one-time rollout
migration changes only AWS_SESSION_TOKEN on an explicitly identified owner.
No Secret value is read and no Job, world or volume is created or replaced.
"""
import argparse
import copy
import json
import re
import subprocess


def patch_for(cron, room, expected_uid):
    owner = next((o for o in cron['metadata'].get('ownerReferences', []) if o.get('controller')), {})
    if (owner.get('apiVersion') != 'gaming.bingops.com/v1alpha1' or owner.get('kind') != 'GameRoom'
            or owner.get('uid') != expected_uid or room['metadata']['uid'] != expected_uid
            or owner.get('name') != room['metadata']['name']
            or cron['metadata'].get('labels', {}).get('gaming.bingops.com/room-uid') != expected_uid):
        raise ValueError('GameRoom ownership differs from the explicit migration target')
    world = room['spec']['world']
    containers = cron['spec']['jobTemplate']['spec']['template']['spec']['containers']
    if len(containers) != 1 or containers[0].get('command') != ['/usr/local/bin/backup-server']:
        raise ValueError('Not the expected generated backup container')
    env = containers[0]['env']; entries = {e['name']: e for e in env}
    if entries.get('RESTIC_REPOSITORY', {}).get('value') != world['repository']:
        raise ValueError('Backup repository differs from its GameRoom')
    for key in ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'RESTIC_PASSWORD']:
        if entries.get(key, {}).get('valueFrom', {}).get('secretKeyRef', {}).get('name') != world['credentialsSecretRef']:
            raise ValueError('Backup credentials differ from their GameRoom')
    desired = dict(name='AWS_SESSION_TOKEN', valueFrom=dict(secretKeyRef=dict(
        name=world['credentialsSecretRef'], key='AWS_SESSION_TOKEN', optional=True)))
    if entries.get('AWS_SESSION_TOKEN') == desired:
        return []
    base = '/spec/jobTemplate/spec/template/spec/containers/0/env'
    index = next((i for i,e in enumerate(env) if e['name'] == 'AWS_SESSION_TOKEN'), None)
    return [dict(op='test', path='/metadata/uid', value=cron['metadata']['uid']),
            dict(op='test', path='/metadata/resourceVersion', value=cron['metadata']['resourceVersion']),
            dict(op='test', path=base, value=copy.deepcopy(env)),
            dict(op='replace' if index is not None else 'add', path=base+'/'+(str(index) if index is not None else '-'), value=desired)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context', default='labprod')
    parser.add_argument('--cronjob', required=True)
    parser.add_argument('--gameroom-uid', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,251}', args.cronjob):
        parser.error('Invalid CronJob name')
    prefix = ['kubectl', '--context', args.context, '--request-timeout=20s', '-n', 'gaming']
    def request(arguments):
        result = subprocess.run(prefix+arguments, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise RuntimeError('Kubernetes request rejected; response withheld')
        return json.loads(result.stdout)
    cron = request(['get', 'cronjob', args.cronjob, '-o', 'json'])
    ref = next((o for o in cron['metadata'].get('ownerReferences', []) if o.get('controller') and o.get('kind') == 'GameRoom'), None)
    if not ref:
        raise ValueError('CronJob has no GameRoom controller')
    room = request(['get', 'gameroom', ref['name'], '-o', 'json'])
    patch = patch_for(cron, room, args.gameroom_uid)
    if patch and args.apply:
        request(['patch', 'cronjob', args.cronjob, '--type=json', '-p', json.dumps(patch), '-o', 'json'])
    print(json.dumps(dict(session_token_already_configured=not patch, migration_required=bool(patch),
                          applied=bool(patch and args.apply), secret_values_read=False, jobs_started=False)))


if __name__ == '__main__':
    main()
