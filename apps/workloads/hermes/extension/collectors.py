"""Bounded read-only collectors. Source text never becomes executable code."""
from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import socket
import sqlite3
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.parse import quote
from urllib.error import HTTPError

from .core import canonical_url, parse_yaml

MAX_BYTES = 2 * 1024 * 1024


def text(value, limit=1800):
    return html.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))[:limit]


def public_url(url):
    canonical_url(url)
    host = urlsplit(url).hostname
    for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("private source address refused")
    return url


class PublicRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, *, json_data=False):
    public_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": "LabOps-Daily-Briefing/1.0", "Accept": "application/json, application/atom+xml, application/rss+xml, */*"})
    with urllib.request.build_opener(PublicRedirects()).open(request, timeout=15) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("source exceeds size limit")
    return json.loads(raw) if json_data else raw


def feed(source, *, now=None, lookback_days=7):
    raw = fetch(source["url"])
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("DTD/entity declarations refused")
    root = ET.fromstring(raw)
    result = []
    for entry in list(root.findall(".//item"))[:30] + list(root.findall("{http://www.w3.org/2005/Atom}entry"))[:30]:
        def find(name):
            node = entry.find(name)
            if node is None:
                node = entry.find("{http://www.w3.org/2005/Atom}" + name)
            return node
        def value(name):
            node = find(name)
            return node.text if node is not None else ""
        link = find("link")
        url = (link.attrib.get("href") or link.text) if link is not None else ""
        if not url:
            continue
        published = value("pubDate") or value("published") or value("updated")
        try:
            stamp = parsedate_to_datetime(published) if "," in published else datetime.fromisoformat(published.replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if (now or time.time()) - stamp.timestamp() > lookback_days * 86400:
                continue
        except (ValueError, TypeError, AttributeError):
            published = "date non fournie — à vérifier"
        try:
            url = canonical_url(url)
        except ValueError:
            continue
        result.append(dict(title=text(value("title"), 180), url=url, published=published,
                           excerpt=text(value("description") or value("summary") or value("content")),
                           tags=source.get("tags", [source["name"]]), source=source["name"]))
    return result


def weather(config):
    query = urlencode(dict(latitude=config["latitude"], longitude=config["longitude"], timezone="Europe/Paris", forecast_days=4,
                           temperature_unit="celsius", wind_speed_unit="kmh",
                           current="temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m",
                           hourly="temperature_2m,weather_code,is_day",
                           daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max,sunrise,sunset"))
    url = "https://api.open-meteo.com/v1/forecast?" + query
    data = fetch(url, json_data=True)
    current, hourly = data.get("current", {}), data.get("hourly", {})
    # Compare local ISO instants from the same API response, including midnight.
    upcoming = [dict(time=stamp, **{key: values[i] for key, values in hourly.items() if key != "time"})
                for i, stamp in enumerate(hourly.get("time", [])) if stamp > current.get("time", "")][:4] if current else []
    collected = datetime.now(timezone.utc).isoformat()
    result = []
    for i, day in enumerate(data["daily"]["time"]):
        facts = {key: value[i] for key, value in data["daily"].items()}
        facts["collected_at"] = collected
        if current.get("time", "").startswith(day):
            facts.update(current=current, hourly=upcoming)
        result.append(dict(title=f"Antibes · {day}", url=url + "&start_date=" + day + "&end_date=" + day,
                           excerpt=json.dumps(facts, ensure_ascii=False), tags=["Antibes", "météo"], source="Open-Meteo", published=day))
    return result


def compatible_release(name,prefix,before):
    """Find a published same-major upgrade, even outside the newest monorepo releases."""
    from .update_catalog import version,eligibility
    major=version(before)[0]
    leading_v='v' if not prefix and str(before).startswith('v') else ''
    query=prefix+leading_v+str(major)+'.'
    rows=fetch('https://api.github.com/repos/'+name+'/git/matching-refs/tags/'+quote(query,safe=''),json_data=True)
    if not isinstance(rows,list):raise ValueError('Expected upstream tag references')
    tags=set()
    for row in rows:
        ref=row.get('ref','')
        if not ref.startswith('refs/tags/'+prefix):continue
        tag=ref[len('refs/tags/'):]
        if eligibility(before,tag[len(prefix):])=='eligible':tags.add(tag)
    for tag in sorted(tags,key=lambda t:version(t[len(prefix):]),reverse=True)[:3]:
        try:data=fetch('https://api.github.com/repos/'+name+'/releases/tags/'+quote(tag,safe=''),json_data=True)
        except HTTPError as error:
            if error.code==404:continue
            raise
        if data.get('tag_name')==tag and data.get('draft') is False and data.get('prerelease') is False:
            return dict(data,html_url='https://github.com/'+name+'/releases/tag/'+tag)
    if tags:raise ValueError('No published stable release verified among latest matching tags')
    return None


def releases(repositories):
    result = []
    for repo in repositories:
        name = repo["repo"]
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", name):
            raise ValueError("invalid GitHub repository")
        # /latest excludes draft and prerelease; do not recommend a canary build.
        if repo.get("tag_prefix"):
            rows = fetch(f"https://api.github.com/repos/{name}/releases?per_page=30", json_data=True)
            data = next((row for row in rows if not row.get("draft") and not row.get("prerelease") and row["tag_name"].startswith(repo["tag_prefix"])), None)
            if data is None:
                raise ValueError("no matching stable chart release in latest 30 releases")
        else:
            data = fetch(f"https://api.github.com/repos/{name}/releases/latest", json_data=True)
        editions=[data]
        from .update_catalog import CATALOG,eligibility
        known=next((v for v in CATALOG.values() if v[0].lower()==name.lower()),None)
        before=None;lookup_error=None
        if known and repo.get('installed'):
            before=repo['installed'][len(known[1]):]
            try:compatible=compatible_release(name,known[1],before)
            except Exception as error:compatible=None;lookup_error=type(error).__name__
            if compatible and compatible['tag_name']!=data['tag_name']:editions.insert(0,compatible)
        for release in editions:
            facts=dict(declared_in_git=before if before is not None else repo.get('installed'),offered_version=release['tag_name'][len(known[1]):] if known else release['tag_name'],
                eligibility=eligibility(before,release['tag_name'][len(known[1]):]) if before is not None else 'dedicated_procedure',
                compatible_lookup_error=lookup_error,notes=text(release.get('body')))
            result.append(dict(title=f"{name} · {release['tag_name']}", url=release["html_url"],
                               published=release.get("published_at"), tags=repo.get("tags", [name.split("/")[1]]), source="GitHub Releases",
                               excerpt=json.dumps(facts,ensure_ascii=False)))
    return result


def sponsorship_evidence(description):
    description = re.sub(r"\s+", " ", text(description, 30000))
    negative = (r"\b(?:no|without)\s+(?:visa\s+|work\s+pass\s+|employer\s+)?sponsorship\b|"
                r"\b(?:visa|work pass|employment pass|s pass)\s+sponsorship\s+(?:is\s+)?(?:not|unavailable)\b|"
                r"\b(?:not|cannot|unable|won't)\b[^.!?]{0,60}\b(?:sponsor|sponsorship)\b|"
                r"\b(?:singaporeans?|citizens?|permanent residents?|prs?)\s+(?:(?:and|or)\s+(?:singaporeans?|citizens?|permanent residents?|prs?)\s+)?only\b|"
                r"\bonly\s+(?:singaporeans?|citizens?|permanent residents?|prs?)\b|"
                r"\b(?:must|required to)\b[^.!?]{0,60}\b(?:existing|valid|current)\s+(?:work pass|work visa|right to work)\b|"
                r"\b(?:must|required to)\b[^.!?]{0,60}\b(?:already|have|hold)\b[^.!?]{0,30}\bright to work\b")
    if re.search(negative, description, re.I):
        return None
    positive = (r"\b(?:visa|work visa|work pass|employment pass|s pass)\s+sponsorship\s+(?:is\s+)?(?:available|provided|offered|supported)\b|"
                r"\b(?:we|company|employer)\s+(?:will\s+|can\s+|may\s+)?(?:provide|offer|support)\s+(?:visa|work pass|employment pass|s pass)\s+sponsorship\b|"
                r"\b(?:we|company|employer)\s+(?:will|can)\s+sponsor\s+(?:your|a|an|the)\s+(?:visa|work pass|employment pass|s pass)\b")
    match = re.search(positive, description, re.I)
    return description[max(0, match.start()-40):match.end()+100] if match else None


def jobs(config):
    result = []
    for query in config.get("queries", ["devops", "site reliability engineer", "platform engineer"]):
        url = "https://api.mycareersfuture.gov.sg/v2/jobs?" + urlencode(dict(search=query, limit=20, page=0, sortBy="new_posting_date"))
        data = fetch(url, json_data=True)
        for job in data.get("results", []):
            metadata = job.get("metadata", {})
            if job.get("address", {}).get("isOverseas") or metadata.get("deletedAt"):
                continue
            if (metadata.get("expiryDate") or "9999") < datetime.now(timezone.utc).date().isoformat():
                continue
            title = text(job.get("title"), 180)
            if not any(term in title.lower() for term in ("devops", "cloud", "platform", "reliability", "sre", "kubernetes")):
                continue
            evidence = sponsorship_evidence(job.get("description", ""))
            if config.get("require_explicit_sponsorship", False) and not evidence:
                continue
            result.append(dict(title=title, url=metadata["jobDetailsUrl"], published=metadata.get("newPostingDate"),
                               source="MyCareersFuture", tags=["Singapour", query],
                               excerpt=json.dumps(dict(company=job.get("postedCompany", {}).get("name"),
                                                       salary=job.get("salary"), experience=job.get("minimumYearsExperience"),
                                                       description=text(job.get("description"), 900),
                                                       sponsorship_evidence=evidence,
                                                       work_pass="Sponsoring mentionné dans l'annonce; pass et éligibilité à confirmer par l'employeur et le MOM" if evidence else "Éligibilité et sponsoring non vérifiés",
                                                       application_route="MyCareersFuture est une source de veille publique; la candidature sur ce portail exige Singpass et est réservée aux citoyens/PR. Retrouver le poste sur le site carrière employeur, sans inventer d'URL"), ensure_ascii=False)))
    return result


def discovery(config):
    from datetime import timedelta
    since = (datetime.now(timezone.utc) - timedelta(days=config.get("days", 90))).date().isoformat()
    query = config.get("query", "topic:self-hosted stars:>20") + " created:>" + since
    data = fetch("https://api.github.com/search/repositories?" + urlencode(dict(q=query, sort="stars", per_page=20)), json_data=True)
    return [dict(title=item["full_name"], url=item["html_url"], published=item["created_at"],
                 excerpt=json.dumps(dict(description=item.get("description"), stars=item["stargazers_count"],
                                         license=(item.get("license") or {}).get("spdx_id"), updated=item["updated_at"])),
                 tags=(item.get("topics") or ["self-hosted"])[:8], source="GitHub repository search") for item in data.get("items", []) if not item.get("archived")]


def product_requests(config):
    from datetime import timedelta
    since=(datetime.now(timezone.utc)-timedelta(days=config.get('days',14))).date().isoformat()
    query='is:issue is:open label:enhancement comments:>2 updated:>='+since
    data=fetch('https://api.github.com/search/issues?'+urlencode(dict(q=query,sort='updated',order='desc',per_page=15)),json_data=True)
    result=[]
    for row in data.get('items',[])[:15]:
        if row.get('pull_request') or row.get('state')!='open':continue
        url=row.get('html_url','')
        if urlsplit(url).hostname!='github.com' or not re.fullmatch(r'/[^/]+/[^/]+/issues/[0-9]+',urlsplit(url).path):continue
        result.append(dict(title=text(row.get('title'),180),url=canonical_url(url),published=row.get('created_at','date inconnue'),
            excerpt=json.dumps(dict(request=text(row.get('body'),1600),updated=row.get('updated_at'),comments=row.get('comments'),
                interpretation='Demande publique individuelle, pas une validation de marché ni une volonté de payer.'),ensure_ascii=False),
            source='GitHub feature requests',tags=['besoin-produit','demande-utilisateur']))
    return result


def compact_observation(result):
    """Keep complete counters and each source; never truncate JSON after Pods."""
    pods, apps, events = result["pods"], result["applications"], result["events"]
    attention = [p for p in pods if p["phase"] not in {"Running", "Succeeded"} or (p["phase"] == "Running" and not p.get("ready", True))]
    unhealthy = [a for a in apps if a["health"] != "Healthy" or a["sync"] != "Synced"]
    observation = dict(format="labops-observation-v2", collected_at=datetime.now(timezone.utc).isoformat(),
                pods=dict(total=len(pods), phases=dict(Counter(p["phase"] for p in pods)),
                          attention=attention[:12], attention_omitted=max(0, len(attention)-12),
                          highest_restarts=sorted((p for p in pods if p["restarts"]), key=lambda p: p["restarts"], reverse=True)[:5],
                          restart_semantics="Compteurs cumulés, pas une hausse récente démontrée"),
                applications=dict(total=len(apps), healthy=len(apps)-len(unhealthy), attention=unhealthy[:12],
                                  attention_omitted=max(0, len(unhealthy)-12)),
                events=dict(total=len(events), recent=sorted(events, key=lambda e: e.get("last_observed") or "", reverse=True)[:12]))
    if 'incidents' in result:
        observation['incidents'] = result['incidents']
    return observation


def tracked_incidents(path):
    try:
        with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
            rows = db.execute('SELECT payload,last_received FROM production_incidents').fetchall()
        active = [(json.loads(payload), received) for payload, received in rows if json.loads(payload)['status']=='firing']
        return dict(available=True, origin='Derniers états reçus par Hermes, pas une requête directe à Prometheus',
            groups=len(active), alerts=sum(sum(a['status']=='firing' for a in payload['alerts']) for payload,_ in active),
            oldest_receipt_age_seconds=max([time.time()-received for _,received in active] or [0]),
            items=[dict(alertname=p['labels']['alertname'], namespace=p['labels'].get('namespace'), severity=p['labels'].get('severity')) for p,_ in active][:8])
    except (OSError, sqlite3.Error, ValueError, KeyError):
        return dict(available=False, origin='Suivi des incidents indisponible ; ne pas conclure à zéro alerte')


def cluster_status(config):
    token_dir = Path(os.environ.get("BRIEFING_OBSERVER_DIR", "/var/run/hermes-observer"))
    context = ssl.create_default_context(cafile=str(token_dir / "ca.crt"))
    # This one configured private endpoint has an explicitly scoped observer token.
    endpoint = config["endpoint"]
    result = {}
    for label, path in {"pods": "/api/v1/pods", "events": "/api/v1/events", "applications": "/apis/argoproj.io/v1alpha1/namespaces/argocd-system/applications"}.items():
        request = urllib.request.Request(endpoint + path, headers={"Authorization": "Bearer " + (token_dir / "token").read_text().strip()})
        with urllib.request.urlopen(request, context=context, timeout=15) as response:
            data = json.loads(response.read(MAX_BYTES + 1))
        if label == "pods":
            result[label] = [dict(namespace=p["metadata"]["namespace"], name=p["metadata"]["name"],
                                  phase=p.get("status", {}).get("phase"),
                                  ready=any(c.get("type") == "Ready" and c.get("status") == "True" for c in p.get("status", {}).get("conditions", [])),
                                  workload_kind=next((o.get("kind") for o in p["metadata"].get("ownerReferences", []) if o.get("controller")), None),
                                  restarts=sum(c.get("restartCount", 0) for c in p.get("status", {}).get("containerStatuses", []))) for p in data["items"]]
        elif label == "events":
            # Never include event.message or Pod env/spec: those may disclose credentials.
            result[label] = [dict(reason=e.get("reason"), count=e.get("count"), namespace=e["metadata"]["namespace"],
                                  last_observed=e.get("lastTimestamp") or e.get("eventTime") or e["metadata"].get("creationTimestamp"),
                                  object=e.get("involvedObject", {}).get("name")) for e in data["items"] if e.get("type") == "Warning"]
        else:
            result[label] = [dict(name=a["metadata"]["name"], health=a.get("status", {}).get("health", {}).get("status"),
                                  sync=a.get("status", {}).get("sync", {}).get("status")) for a in data["items"]]
    result['incidents'] = tracked_incidents(Path(os.environ.get('HERMES_HOME', '/opt/data'))/'daily-briefing/state.sqlite3')
    return [dict(title="LabOps · état observé", url="https://status.lab.bingo/?snapshot=" + str(int(time.time()//3600)),
                 published=datetime.now(timezone.utc).isoformat(), excerpt=json.dumps(compact_observation(result)), tags=["labprod"], source="Kubernetes observer (read-only)")]


def collect(channel, *, store=None):
    if "trends" in channel:
        from .trends import collect as collect_trends
        rows, errors = collect_trends(channel["trends"],store=store)
        for row in rows:
            row["seen_at"] = time.time()
        return rows, errors
    candidates, errors = [], []
    tasks = []
    for source in channel.get("feeds", []):
        tasks.append((source["name"], lambda source=source: feed(source)))
    for repo in channel.get("repositories", []):
        tasks.append((repo["repo"], lambda repo=repo: releases([repo])))
    if channel.get("inventory"):
        inventory = parse_yaml(Path(os.environ.get("BRIEFING_INVENTORY", "/etc/labops-briefings/inventory.yaml")).read_text())
        for repo in inventory["repositories"]:
            tasks.append((repo["repo"], lambda repo=repo: releases([repo])))
    if "weather" in channel:
        tasks.append(("Open-Meteo", lambda: weather(channel["weather"])))
    if "jobs" in channel:
        tasks.append(("MyCareersFuture", lambda: jobs(channel["jobs"])))
    if "discovery" in channel:
        tasks.append(("GitHub discovery", lambda: discovery(channel["discovery"])))
    if 'product_requests' in channel:
        tasks.append(('GitHub feature requests',lambda:product_requests(channel['product_requests'])))
    if "cluster" in channel:
        tasks.append(("Kubernetes observer", lambda: cluster_status(channel["cluster"])))
    for label, task in tasks:
        try:
            rows=task()
            candidates.extend(rows[:channel['per_source_limit']] if 'per_source_limit' in channel else rows)
        except Exception as error:
            # Exception messages and URLs can contain upstream credentials: record type only.
            errors.append(dict(source=label, error=type(error).__name__))
    # Local, reviewed training prompts are not fabricated news.
    for item in channel.get("exercises", []):
        candidates.append(dict(item, tags=["CKA", item["title"]], source="Exercice LabOps", published="exercice, pas une actualité"))
    for item in candidates:
        item["seen_at"] = time.time()
    return candidates[:150], errors
