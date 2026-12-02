"""Bounded read-only collectors. Source text never becomes executable code."""
from __future__ import annotations

import html
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit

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
                           daily="weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max,sunrise,sunset"))
    url = "https://api.open-meteo.com/v1/forecast?" + query
    data = fetch(url, json_data=True)
    return [dict(title=f"Antibes · {day}", url=url + "&start_date=" + day + "&end_date=" + day,
                 excerpt=json.dumps({key: value[i] for key, value in data["daily"].items()}, ensure_ascii=False),
                 tags=["Antibes", "météo"], source="Open-Meteo", published=day)
            for i, day in enumerate(data["daily"]["time"])]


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
        result.append(dict(title=f"{name} · {data['tag_name']}", url=data["html_url"],
                           published=data.get("published_at"), tags=repo.get("tags", [name.split("/")[1]]), source="GitHub Releases",
                           excerpt=f"Version déclarée dans LabOps: {repo.get('installed', 'voir inventaire')}. " + text(data.get("body"))))
    return result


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
            result.append(dict(title=title, url=metadata["jobDetailsUrl"], published=metadata.get("newPostingDate"),
                               source="MyCareersFuture", tags=["Singapour", query],
                               excerpt=json.dumps(dict(company=job.get("postedCompany", {}).get("name"),
                                                       salary=job.get("salary"), experience=job.get("minimumYearsExperience"),
                                                       description=text(job.get("description"), 900),
                                                       work_pass="Éligibilité et sponsoring non vérifiés"), ensure_ascii=False)))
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
                                  restarts=sum(c.get("restartCount", 0) for c in p.get("status", {}).get("containerStatuses", []))) for p in data["items"]]
        elif label == "events":
            # Never include event.message or Pod env/spec: those may disclose credentials.
            result[label] = [dict(reason=e.get("reason"), count=e.get("count"), namespace=e["metadata"]["namespace"],
                                  last_observed=e.get("lastTimestamp") or e.get("eventTime") or e["metadata"].get("creationTimestamp"),
                                  object=e.get("involvedObject", {}).get("name")) for e in data["items"] if e.get("type") == "Warning"][-30:]
        else:
            result[label] = [dict(name=a["metadata"]["name"], health=a.get("status", {}).get("health", {}).get("status"),
                                  sync=a.get("status", {}).get("sync", {}).get("status")) for a in data["items"]]
    return [dict(title="LabOps · état observé", url="https://status.lab.bingo/?snapshot=" + str(int(time.time()//3600)),
                 published=datetime.now(timezone.utc).isoformat(), excerpt=json.dumps(result)[:18000], tags=["labprod"], source="Kubernetes observer (read-only)")]


def collect(channel):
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
    if "cluster" in channel:
        tasks.append(("Kubernetes observer", lambda: cluster_status(channel["cluster"])))
    for label, task in tasks:
        try:
            candidates.extend(task())
        except Exception as error:
            # Exception messages and URLs can contain upstream credentials: record type only.
            errors.append(dict(source=label, error=type(error).__name__))
    # Local, reviewed training prompts are not fabricated news.
    for item in channel.get("exercises", []):
        candidates.append(dict(item, tags=["CKA", item["title"]], source="Exercice LabOps", published="exercice, pas une actualité"))
    for item in candidates:
        item["seen_at"] = time.time()
    return candidates[:150], errors
