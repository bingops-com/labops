"""Bounded editorial inputs: dated announcements plus measured HN discussion."""
from __future__ import annotations

import json
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlencode

from . import collectors
from .core import canonical_url

TOPICS = ("IA", "DevOps", "Crypto")


class ArticleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ignored = 0
        self.parts = []
        self.published = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'meta' and (values.get('property') or values.get('name')) in {'article:published_time', 'datePublished', 'pubdate', 'date'}:
            self.published = values.get('content') or self.published
        if tag == 'time' and not self.published:
            self.published = values.get('datetime')
        if tag in {"script", "style", "nav", "header", "footer"}:
            self.ignored += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "nav", "header", "footer"}:
            self.ignored = max(0, self.ignored-1)

    def handle_data(self, data):
        if not self.ignored and data.strip():
            self.parts.append(data.strip())


def fresh(published, now):
    try:
        date = parsedate_to_datetime(published) if "," in published else datetime.fromisoformat(published.replace("Z", "+00:00"))
        return date.tzinfo is not None and -900 <= now-date.timestamp() <= 48*3600
    except (ValueError, TypeError, AttributeError):
        return False


def collect(config, *, now=None):
    now = time.time() if now is None else now
    result, errors = [], []
    for topic in TOPICS:
        settings = config[topic]
        candidates = {}
        for source in settings.get("feeds", [])[:4]:
            try:
                for row in collectors.feed(source, now=now, lookback_days=2):
                    if fresh(row["published"], now):
                        row.update(topic=topic, tags=[topic, *row.get("tags", [])], evidence="dated feed", signals={})
                        candidates[row["url"]] = row
            except Exception as error:
                errors.append(dict(source=topic+" · "+source["name"], error=type(error).__name__))
        popular = {}
        for query in settings.get("queries", [])[:2]:
            try:
                data = collectors.fetch("https://hn.algolia.com/api/v1/search?"+urlencode(dict(
                    query=query, tags="story", numericFilters=f"created_at_i>{int(now-48*3600)},points>29", hitsPerPage=8)), json_data=True)
                for hit in data.get("hits", [])[:8]:
                    if not fresh(hit.get("created_at"), now):
                        continue
                    try:
                        url = canonical_url(hit.get("url"))
                    except ValueError:
                        continue
                    points, comments = max(0, int(hit.get("points") or 0)), max(0, int(hit.get("num_comments") or 0))
                    popular[url] = dict(hit=hit, score=points+2*comments, signals=dict(points=points, comments=comments,
                        discussion_url="https://news.ycombinator.com/item?id="+str(int(hit["objectID"]))))
            except Exception as error:
                errors.append(dict(source=topic+" · Hacker News · "+query, error=type(error).__name__))
        for url, trend in sorted(popular.items(), key=lambda p:p[1]["score"], reverse=True)[:3]:
            if url not in candidates:
                try:
                    parser = ArticleText()
                    parser.feed(collectors.fetch(url).decode("utf-8", errors="replace"))
                    if not fresh(parser.published, now):
                        raise ValueError("original publication date not verified as recent")
                    excerpt = " ".join(parser.parts)[:6000]
                    if len(excerpt) < 200:
                        raise ValueError("insufficient linked article text")
                    hit = trend["hit"]
                    candidates[url] = dict(title=collectors.text(hit["title"], 180), url=url, published=parser.published,
                        excerpt=excerpt, tags=[topic], source="Article discuté sur Hacker News", topic=topic, evidence="linked article text")
                except Exception as error:
                    errors.append(dict(source=topic+" · article discuté", error=type(error).__name__))
            if url in candidates:
                candidates[url]["signals"] = trend["signals"]
        rows = list(candidates.values())
        for row in rows:
            row.setdefault("signals", {})
            row["discussion_url"] = row["signals"].get("discussion_url", "")
            # Keep source facts and measured popularity visible to the editor.
            row["excerpt"] = json.dumps(dict(article=row["excerpt"], public_signals=row["signals"], evidence=row["evidence"],
                caveat="HN measures this community only; popularity is not proof of importance or market impact."), ensure_ascii=False)
        rows.sort(key=lambda r:r["signals"].get("points", 0)+2*r["signals"].get("comments", 0), reverse=True)
        result.append(rows[:10])
    # Round-robin preserves all three topics inside the 30-source model budget.
    rows = [rows[i] for i in range(10) for rows in result if i < len(rows)]
    preferred = {}
    for row in rows:
        if row['url'] not in preferred or row['evidence'] == 'dated feed':
            preferred[row['url']] = row
    return [row for row in rows if preferred[row['url']] is row], errors


def validate_items(store, items):
    topics = [store.source_detail(item["source_id"]).get("topic") for item in items]
    if any(topic not in TOPICS for topic in topics) or len(set(topics)) != len(topics):
        raise ValueError("select at most one sourced event per trend topic")
