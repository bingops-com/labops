"""Validate Grafana JSON and exercise the real PromQL with the deployed promtool version."""
import json
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
RULES = ROOT/'apps/platform/observability/labprod/operations-rules.yaml'


def series(name, namespace, cronjob, values):
    return dict(series=f'{name}{{namespace="{namespace}",cronjob="{cronjob}"}}', values=values)


def expectation(name, when, labels=None):
    result = []
    if labels:
        value = dict(__name__='ALERTS', alertname=name, alertstate='firing', severity='warning', **labels)
        result = [dict(labels='{'+','.join(f'{k}="{v}"' for k,v in sorted(value.items()))+'}', value=1)]
    return dict(expr=f'ALERTS{{alertname="{name}",alertstate="firing"}}', eval_time=when, exp_samples=result)


def main():
    rule = yaml.safe_load(RULES.read_text())['spec']
    dashboards = {}
    for path in sorted((ROOT/'apps/platform/observability/base').glob('grafana*.yaml')):
        dashboards[path.name] = yaml.safe_load(path.read_text()).get('data', {})
        for value in dashboards[path.name].values():
            data = json.loads(value)
            assert len({p['id'] for p in data['panels']}) == len(data['panels'])
    digest=hashlib.sha256(json.dumps(dashboards,sort_keys=True).encode()).hexdigest()
    monitoring=ROOT/'apps/gitops/clusters/labprod/monitoring.yaml'
    annotation='labops.bingops.com/dashboards-sha256'
    if '--update-dashboard-revision' in sys.argv:
        content=monitoring.read_text()
        if annotation in content:
            content=re.sub(r'('+re.escape(annotation)+r': )[^\n]+',r'\g<1>'+digest,content)
        else:
            content=content.replace('        grafana:\n','        grafana:\n          podAnnotations:\n            '+annotation+': '+digest+'\n')
        monitoring.write_text(content)
        print('Updated declarative Grafana dashboard revision; no deployment performed.')
        return
    grafana=yaml.safe_load(monitoring.read_text())['spec']['source']['helm']['valuesObject']['grafana']
    assert grafana.get('podAnnotations',{}).get(annotation)==digest, 'Run check_observability.py --update-dashboard-revision after editing dashboards'
    with tempfile.TemporaryDirectory() as temp:
        directory=Path(temp)
        (directory/'rules.yaml').write_text(yaml.safe_dump(rule))
        tests=[]
        for name, namespace, cronjob, hours, success, suspended in [
            ('daily stale', 'affine', 'affine-backup', 30, '1+0x2460', False),
            ('daily recovered', 'affine', 'affine-backup', 30, '1+0x1799 108000+0x660', False),
            ('daily suspended', 'affine', 'affine-backup', 30, None, True),
            ('daily never succeeded', 'hermes', 'hermes-backup', 30, None, False),
            ('GaaS state freshness', 'gaming', 'gaas-state-backup', 2, '1+0x2460', False)]:
            rows=[series('kube_cronjob_info', namespace, cronjob, '1+0x2460'),
                  series('kube_cronjob_created', namespace, cronjob, '1+0x2460'),
                  series('kube_cronjob_spec_suspend', namespace, cronjob, ('1' if suspended else '0')+'+0x2460')]
            if success:
                rows.append(series('kube_cronjob_status_last_successful_time', namespace, cronjob, success))
            labels=dict(namespace=namespace, cronjob=cronjob)
            stale=bool(success and not suspended and name!='daily recovered')
            never=not success and not suspended
            tests.append(dict(name=name, interval='1m', input_series=rows, promql_expr_test=[
                expectation('LabOpsBackupStale', f'{hours-1}h'),
                expectation('LabOpsBackupStale', f'{hours+1}h', labels if stale else None),
                expectation('LabOpsBackupNeverSucceeded', f'{hours+1}h', labels if never else None)]))
        tests.append(dict(name='Notice outbox is monitored as well as cards', interval='1m', input_series=[
            dict(series='hermes_discord_oldest_notice_seconds', values='600+0x10')], promql_expr_test=[
                expectation('HermesNotificationDeliveryDelayed', '1m'),
                expectation('HermesNotificationDeliveryDelayed', '6m', dict(namespace='hermes'))]))
        (directory/'tests.yaml').write_text(yaml.safe_dump(dict(rule_files=['rules.yaml'], evaluation_interval='1m', tests=tests)))
        tool=os.environ.get('PROMTOOL', 'promtool')
        subprocess.run([tool, 'check', 'rules', 'rules.yaml'], cwd=directory, check=True)
        subprocess.run([tool, 'test', 'rules', 'tests.yaml'], cwd=directory, check=True)
    print('PASS: Grafana dashboards and backup/notification rule scenarios.')


if __name__ == '__main__':
    main()
