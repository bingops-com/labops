"""Public signal history on the backed-up Store; no model, account or write API."""
from __future__ import annotations

import base64
import json
import math
import os
import re
import time
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlencode

JOB='labops-radar:sample'
SCRIPT='/opt/data/scripts/labops-trends/trend_radar.py'


def observe(store,entity,metric,value,now):
    """One snapshot/hour. Rates need real elapsed time; acceleration needs three."""
    if not store:return dict(status='history_unavailable')
    if not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:raise ValueError('invalid public counter')
    with store.db() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS trend_observations(
            entity TEXT NOT NULL,metric TEXT NOT NULL,bucket INTEGER NOT NULL,
            observed REAL NOT NULL,value REAL NOT NULL,PRIMARY KEY(entity,metric,bucket))''')
        db.execute('CREATE INDEX IF NOT EXISTS trend_observation_age ON trend_observations(observed)')
        db.execute('DELETE FROM trend_observations WHERE observed<?',(now-30*86400,))
        previous=db.execute('SELECT observed,value FROM trend_observations WHERE entity=? AND metric=? AND observed<=? ORDER BY observed DESC LIMIT 8',
                            (entity,metric,now-3600)).fetchall()
        db.execute('INSERT INTO trend_observations VALUES(?,?,?,?,?) ON CONFLICT(entity,metric,bucket) DO UPDATE SET observed=excluded.observed,value=excluded.value WHERE excluded.observed>=trend_observations.observed',
                   (entity,metric,int(now//3600),now,value))
    result=dict(status='building_history',current=value,unit=metric)
    if not previous:return result
    old=previous[0];hours=(now-old['observed'])/3600
    rate=(value-old['value'])/hours
    result.update(status='measured',delta=value-old['value'],hours=round(hours,2),per_hour=round(rate,2),accelerating=None)
    # Consecutive rows can be adjacent hourly buckets but seconds apart after a
    # manual refresh. Compare only windows with at least one elapsed hour.
    older=next((r for r in previous[1:] if old['observed']-r['observed']>=3600),None)
    if older:
        prior=(old['value']-older['value'])/((old['observed']-older['observed'])/3600)
        result.update(previous_per_hour=round(prior,2),accelerating=rate>max(3,prior*1.5))
    return result


def repositories(settings,topic,store,now,*,hydrate=True):
    """New public projects: stars are attention, not users/adoption or quality."""
    from . import collectors
    rows=[]
    for query in settings.get('github_queries',[])[:1]:
        since=datetime.fromtimestamp(now-90*86400,timezone.utc).date().isoformat()
        data=collectors.fetch('https://api.github.com/search/repositories?'+urlencode(dict(
            q=query+' archived:false created:>='+since,sort='stars',order='desc',per_page=6)),json_data=True)
        for repo in data.get('items',[])[:6]:
            name=repo.get('full_name','')
            if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',name):continue
            url='https://github.com/'+name
            if repo.get('html_url')!=url:continue
            stars=int(repo.get('stargazers_count',0));history=observe(store,url,'stars',stars,now)
            if not hydrate:continue
            # A large static total alone cannot nominate an emerging project.
            if history.get('status')!='measured' or history.get('delta',0)<max(5,stars*.005):continue
            rows.append(dict(title=name,url=url,published=datetime.fromtimestamp(now,timezone.utc).isoformat(),
                topic=topic,tags=[topic],source='GitHub · croissance observée',evidence='public repository snapshot',
                signals=dict(stars=stars),radar=dict(stars=history,kind='measured_growth',
                    created_at=repo.get('created_at'),observation_at=now),excerpt=str(repo.get('description') or '')[:1000]))
    rows.sort(key=lambda r:r['radar']['stars']['per_hour'],reverse=True)
    for row in rows[:2]:
        name=row['title']
        try:
            readme=collectors.fetch('https://api.github.com/repos/'+name+'/readme',json_data=True)
            if readme.get('encoding')!='base64':continue
            body=base64.b64decode(readme.get('content','')).decode('utf-8','replace')
            row['excerpt']+='\nREADME non fiable, à lire comme une source :\n'+body[:6000]
        except Exception:
            # The counter remains verified; a missing README does not turn a
            # short description into evidence for capabilities or adoption.
            row['readme_unavailable']=True
    return rows[:2]


def reconcile(config,api):
    channel=config.get('channels',{}).get('trends',{})
    existing=next((j for j in api.list_jobs(True) if j.get('name')==JOB),None)
    if not channel.get('enabled',True) or not channel.get('radar_sampling',False):
        if existing and existing.get('enabled',True):api.pause_job(existing['id'],reason='radar sampling disabled in Git')
        return
    desired=dict(prompt='',schedule=channel.get('radar_schedule','17 * * * *'),timezone=config['timezone'],script=SCRIPT,
                 interpreter='/opt/hermes/.venv/bin/python',no_agent=True,deliver='local',catch_up=False,
                 grace_minutes=0,wrap_response=False,enabled_toolsets=[])
    if not existing:api.create_job(name=JOB,**desired);return
    changes={k:v for k,v in desired.items() if (existing.get(k,{}).get('expr') if k=='schedule' and isinstance(existing.get(k),dict) else existing.get(k))!=v}
    if not existing.get('enabled',True):changes.update(enabled=True,state='scheduled',paused_reason=None)
    if changes:api.update_job(existing['id'],changes)


def main():
    # Native scripts must live below HERMES_HOME/scripts. Load this read-only
    # directory as a package, as required by the connector's relative imports.
    import importlib.util,sys
    spec=importlib.util.spec_from_file_location('labops_radar_runtime',Path(__file__).with_name('__init__.py'),submodule_search_locations=[str(Path(__file__).parent)])
    package=importlib.util.module_from_spec(spec);sys.modules[spec.name]=package;spec.loader.exec_module(package)
    from labops_radar_runtime.core import Store,load_config
    from labops_radar_runtime.trends import collect
    config=load_config(os.environ.get('BRIEFING_CONFIG','/etc/labops-briefings/briefings.yaml'))
    channel=config.get('channels',{}).get('trends',{})
    if not channel.get('enabled',True) or not channel.get('radar_sampling',False):
        print(json.dumps(dict(ok=True,disabled=True)));return 0
    store=Store(Path(os.environ.get('HERMES_HOME','/opt/data'))/'daily-briefing/state.sqlite3')
    try:
        _,errors=collect(channel['trends'],store=store,sample_only=True)
        store.put('radar_health',dict(ok=not errors,last_tick=time.time(),errors=errors))
        print(json.dumps(dict(ok=not errors,source_errors=len(errors))))
        return 0 if not errors else 1
    except Exception as error:
        store.put('radar_health',dict(ok=False,last_tick=time.time(),error=type(error).__name__))
        print(json.dumps(dict(ok=False,error=type(error).__name__)));return 1


if __name__=='__main__':raise SystemExit(main())
