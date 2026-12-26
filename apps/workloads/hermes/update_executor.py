#!/usr/bin/env python3
"""Trusted CI pin updater. Only catalogue fields and the generated inventory may change."""
import argparse
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
import yaml

ROOT=Path(__file__).resolve().parents[3]
spec=importlib.util.spec_from_file_location('update_catalog',Path(__file__).parent/'extension/update_catalog.py')
catalog=importlib.util.module_from_spec(spec);spec.loader.exec_module(catalog)


def run(args,**kwargs):
    result=subprocess.run(args,cwd=ROOT,capture_output=True,text=True,**kwargs)
    if result.returncode:raise RuntimeError('Update validation failed: '+args[0]+'; inspect the CI job')
    return result.stdout


def apply(plan):
    if not isinstance(plan.get('expires_at'),(int,float)) or not time.time()<plan['expires_at']<=time.time()+3600:raise ValueError('Expired or invalid owner selection')
    if not re.fullmatch('[a-f0-9]{40}',plan.get('base_sha','')):raise ValueError('Immutable base required')
    if run(['git','rev-parse','HEAD']).strip()!=plan['base_sha']:raise ValueError('Master moved; collect a fresh selection')
    if run(['git','status','--porcelain']).strip():raise ValueError('Expected clean checkout')
    items=catalog.validate_items(plan['items']);changed=[];charts=[]
    for item in items:
        key=item['component'];repo,prefix,name,application=catalog.CATALOG[key]
        req=urllib.request.Request('https://api.github.com/repos/'+repo+'/releases/tags/'+prefix+item['after'],headers={'User-Agent':'Hubertnetes-LabOps/1.0'})
        with urllib.request.urlopen(req,timeout=20) as response:release=json.load(response)
        if release.get('draft') or release.get('prerelease') or release.get('tag_name')!=prefix+item['after']:raise ValueError('Expected published stable upstream release')
        path=ROOT/name;original=path.read_text();data=yaml.safe_load(original)
        chart=data['spec']['source'];old=str(chart['targetRevision'])
        if set(chart.get('helm',{})) - {'valuesObject','releaseName'}:raise ValueError('Unsupported Helm settings require review')
        pattern=r'(?m)^(\s*targetRevision:\s*[\"\x27]?)'+re.escape(old)+r'([\"\x27]?\s*)$'
        if old!=item['before']:raise ValueError('Declared pin changed')
        updated,count=re.subn(pattern,lambda m:m[1]+item['after']+m[2],original)
        if count!=1:raise ValueError('Version pin must occur exactly once')
        path.write_text(updated);changed.append(name)
        charts.append((chart,item['after'],data['metadata']['name'],data.get('spec',{}).get('destination',{}).get('namespace','default')))
    run(['python','apps/workloads/hermes/build_inventory.py'])
    expected=set(changed)|{'apps/workloads/hermes/clusters/labprod/inventory.yaml'}
    actual=set(run(['git','diff','--name-only']).splitlines())
    if not actual<=expected:raise ValueError('Unexpected file changed')
    documents=list(yaml.safe_load_all((ROOT/'capi/clusters/labprod.yaml').read_text()))
    kube_version=next(d['spec']['version'] for d in documents if d and d.get('kind') in {'TalosControlPlane','KubeadmControlPlane'})
    with tempfile.TemporaryDirectory() as temporary:
        for i,(chart,target,application,namespace) in enumerate(charts):
            values=Path(temporary)/f'values-{i}.yaml';values.write_text(yaml.safe_dump(chart.get('helm',{}).get('valuesObject',{})))
            run(['helm','template',chart.get('helm',{}).get('releaseName',application),chart['chart'],'--repo',chart['repoURL'],'--version',target,'--include-crds','--namespace',namespace,'--kube-version',kube_version,'--values',str(values)])
    run(['kubectl','kustomize','apps/gitops/clusters/labprod'])
    rendered=run(['kubectl','kustomize','--enable-helm','apps/workloads/hermes/clusters/labprod'])
    run(['python','apps/workloads/hermes/tests/check_render.py'],input=rendered)
    run(['python','-m','unittest','discover','-s','apps/workloads/hermes/tests','-q'])
    if not set(run(['git','diff','--name-only']).splitlines())<=expected:raise ValueError('Validation changed an unexpected file')
    run(['git','diff','--check'])
    run(['git','add','--',*sorted(expected)])
    return items


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    plan=json.loads(os.environ['UPDATE_PLAN']);ident=os.environ['UPDATE_REQUEST_ID']
    if not re.fullmatch('[a-f0-9]{16}',ident):raise ValueError('Invalid request id')
    if os.environ.get('GITHUB_REF')!='refs/heads/master':raise ValueError('Executor must run trusted master')
    items=apply(plan)
    if args.apply:
        if time.time()>=plan['expires_at']:raise ValueError('Owner selection expired during validation')
        run(['git','config','user.name','Hubertnetes'])
        run(['git','config','user.email','41898282+github-actions[bot]@users.noreply.github.com'])
        run(['git','commit','-m','Update selected LabOps dependencies\n\nHermes-Update-Request: '+ident])
        run(['git','push','origin','HEAD:master']) # Non-force compare-and-swap; never rebase an approved plan.
    summary=Path(os.environ['GITHUB_STEP_SUMMARY'])
    summary.write_text(('Applied' if args.apply else 'Validated without publishing')+' selected dependencies:\n'+''.join('- '+i['component']+': '+i['before']+' → '+i['after']+'\n' for i in items))
