"""Bounded editorial inputs: dated announcements plus measured HN discussion."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlencode,urlsplit
from concurrent.futures import ThreadPoolExecutor

from . import collectors
from .core import canonical_url

TOPICS = ("IA", "DevOps", "Crypto")
KINDS = {'news': 'Actualité', 'emerging': 'Tendance émergente', 'opportunity': 'À explorer'}
RELEVANCE = {
    'IA': r'\b(ai|llm|artificial intelligence|openai|anthropic|huggingface|qwen|gemini|inference|machine learning)\b',
    'DevOps': r'\b(kubernetes|kube\w*|devops|aws|azure|gcp|docker|terraform|opentofu|observability|cloudflare|infrastructure|ci/cd|linux)\b',
    'Crypto': r'\b(crypto\w*|bitcoin|ethereum|blockchain|defi|stablecoin|quantum|wallet|cftc)\b',
}


class ArticleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ignored = 0
        self.parts = []
        self.published = None
        self.content_depth = 0
        self.article_parts = []
        self.structured = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'meta' and (values.get('property') or values.get('name')) in {'article:published_time', 'datePublished', 'pubdate', 'date'}:
            self.published = self.published or values.get('content')
        if tag == 'time' and not self.published:
            self.published = values.get('datetime')
        if tag in {"script", "style", "nav", "header", "footer"}:
            self.ignored += 1
        if tag in {'article','main'}:self.content_depth+=1
        if tag=='script' and values.get('type')=='application/ld+json':self.structured=[]

    def handle_endtag(self, tag):
        if tag in {"script", "style", "nav", "header", "footer"}:
            self.ignored = max(0, self.ignored-1)
        if tag in {'article','main'}:self.content_depth=max(0,self.content_depth-1)
        if tag=='script' and self.structured is not None:
            try:
                pending=[json.loads(''.join(self.structured))]
                for _ in range(100):
                    if not pending:break
                    value=pending.pop()
                    if isinstance(value,list):pending.extend(value[:30])
                    elif isinstance(value,dict):
                        if value.get('datePublished') and not self.published:self.published=value['datePublished']
                        pending.extend(v for v in value.values() if isinstance(v,(dict,list)))
            except (ValueError,TypeError):pass
            self.structured=None

    def handle_data(self, data):
        if not self.ignored and data.strip():
            self.parts.append(data.strip())
            if self.content_depth:self.article_parts.append(data.strip())
        elif self.structured is not None:self.structured.append(data)

    def text(self):
        return ' '.join(self.article_parts or self.parts)[:6000]


def fresh(published, now):
    try:
        date = parsedate_to_datetime(published) if "," in published else datetime.fromisoformat(published.replace("Z", "+00:00"))
        return date.tzinfo is not None and -900 <= now-date.timestamp() <= 48*3600
    except (ValueError, TypeError, AttributeError):
        return False


def priority(row):
    title=row['title'].casefold()
    important=bool(re.search(r'introduc|launch|intelligence|model|quantum|security|vulnerab|incident|regulat|generally available',title))
    promotional=bool(re.search(r'customer|holiday|case stud|tutorial|lessons from|prompts to try',title))
    try:
        published=row.get('published','')
        stamp=(parsedate_to_datetime(published) if ',' in published else datetime.fromisoformat(published.replace('Z','+00:00'))).timestamp()
    except (ValueError,TypeError,AttributeError):stamp=0
    return (not promotional,important or not row.get('excerpt','').strip(),row.get('signals',{}).get('points',0)+2*row.get('signals',{}).get('comments',0),stamp)


def research(settings,topic,now):
    """One native search per topic; snippets nominate pages, never prove facts."""
    from tools.web_tools import web_search_tool
    query=settings.get('web_search')
    if not query:return []
    from datetime import timezone
    since=datetime.fromtimestamp(now-48*3600,timezone.utc).date().isoformat()
    result=json.loads(web_search_tool(query+' after:'+since,limit=5))
    if not result.get('success'):raise ValueError('native_search_unavailable')
    rows=[]
    for hit in result.get('data',{}).get('web',[])[:5]:
        try:
            url=canonical_url(hit['url']);host=urlsplit(url).hostname
            if not any(host==d or host.endswith('.'+d) for d in settings.get('search_domains',[])):continue
            parser=ArticleText();parser.feed(collectors.fetch(url).decode('utf-8','replace'))
            if not fresh(parser.published,now) or len(parser.text())<200:continue
            rows.append(dict(title=collectors.text(hit.get('title',''),180),url=url,published=parser.published,
                excerpt=parser.text(),topic=topic,tags=[topic],source='Recherche · annonce originale',signals={},
                evidence='dated linked article text'))
        except Exception:continue  # Individual unreadable pages do not become model evidence.
        if len(rows)==2:break
    if result.get('data',{}).get('web') and not rows:raise ValueError('search_article_text_or_date_unverified')
    return rows


def collect(config, *, now=None, store=None, sample_only=False):
    from .trend_radar import observe,repositories
    now = time.time() if now is None else now
    result, errors = [], []
    for topic in TOPICS:
        settings = config[topic]
        candidates = {}
        feeds=settings.get('feeds',[])[:6] if not sample_only else []
        def read_feed(source):
            try:
                return source,collectors.feed(source,now=now,lookback_days=2),None
            except Exception as error:
                return source,[],type(error).__name__
        # Feed diversity precedes the final ten-source budget: a prolific vendor
        # cannot push another publisher's announcement outside the shortlist.
        with ThreadPoolExecutor(max_workers=4) as pool:
            groups=[]
            for source,rows,error in pool.map(read_feed,feeds):
                if error:errors.append(dict(source=topic+' · '+source['name'],error=error))
                group=[]
                for row in rows:
                    if fresh(row['published'],now):
                        row.update(topic=topic,tags=[topic,*row.get('tags',[])],evidence='dated feed',signals={})
                        group.append(row)
                groups.append(group[:10])
        for i in range(10):
            for group in groups:
                if i<len(group):candidates[group[i]['url']]=group[i]
        popular = {}
        for query in settings.get("queries", [])[:4]:
            try:
                data = collectors.fetch("https://hn.algolia.com/api/v1/search?"+urlencode(dict(
                    query=query, tags="story", restrictSearchableAttributes='title,url',numericFilters=f"created_at_i>{int(now-48*3600)},points>4", hitsPerPage=12)), json_data=True)
                for hit in data.get("hits", [])[:12]:
                    if not fresh(hit.get("created_at"), now):
                        continue
                    try:
                        url = canonical_url(hit.get("url"))
                    except ValueError:
                        continue
                    # A matching search word alone (e.g. "cloud" in gaming)
                    # cannot label an unrelated article as DevOps.
                    if settings.get('require_relevance',False) and not re.search(RELEVANCE[topic],str(hit.get('title',''))+' '+url,re.I):continue
                    points, comments = max(0, int(hit.get("points") or 0)), max(0, int(hit.get("num_comments") or 0))
                    discussion='https://news.ycombinator.com/item?id='+str(int(hit['objectID']))
                    radar={metric:observe(store,discussion,metric,value,now) for metric,value in [('points',points),('comments',comments)]}
                    popular[url] = dict(hit=hit, score=points+2*comments, signals=dict(points=points, comments=comments,
                        discussion_url="https://news.ycombinator.com/item?id="+str(int(hit["objectID"]))),radar=radar)
            except Exception as error:
                errors.append(dict(source=topic+" · Hacker News · "+query, error=type(error).__name__))
        for url, trend in sorted(popular.items(), key=lambda p:p[1]["score"], reverse=True)[:3]:
            if sample_only:continue
            if url not in candidates:
                try:
                    parser = ArticleText()
                    parser.feed(collectors.fetch(url).decode("utf-8", errors="replace"))
                    if not fresh(parser.published, now):
                        raise ValueError("original publication date not verified as recent")
                    excerpt = parser.text()
                    if len(excerpt) < 200:
                        raise ValueError("insufficient linked article text")
                    hit = trend["hit"]
                    candidates[url] = dict(title=collectors.text(hit["title"], 180), url=url, published=parser.published,
                        excerpt=excerpt, tags=[topic], source="Article discuté sur Hacker News", topic=topic, evidence="linked article text")
                except Exception as error:
                    errors.append(dict(source=topic+" · article discuté", error=type(error).__name__))
            if url in candidates:
                candidates[url]["signals"] = trend["signals"]
                candidates[url]['radar']=trend['radar']
        try:
            for row in repositories(settings,topic,store,now,hydrate=not sample_only):candidates[row['url']]=row
        except Exception as error:errors.append(dict(source=topic+' · GitHub',error=type(error).__name__))
        # Read the actual announcement, including RSS entries with an empty
        # summary. Their already-verified feed date remains the date evidence.
        def hydrate(row):
            try:
                parser=ArticleText();parser.feed(collectors.fetch(row['url']).decode('utf-8','replace'))
                body=parser.text()
                if len(body)<200:raise ValueError('article_text_unavailable')
                if parser.published:
                    try:
                        date=parsedate_to_datetime(parser.published) if ',' in parser.published else datetime.fromisoformat(parser.published.replace('Z','+00:00'))
                    except (TypeError,AttributeError,ValueError):date=None
                    if date and date.tzinfo and not fresh(parser.published,now):raise ValueError('article_date_conflict')
                row['excerpt']=body;row['evidence']='dated feed and linked article text'
                return None
            except Exception as error:
                row['article_unavailable']=True
                return dict(source=topic+' · lecture des annonces',error=type(error).__name__)
        if settings.get('read_articles',False) and not sample_only:
            targets=sorted((r for r in candidates.values() if r['evidence']=='dated feed'),key=priority,reverse=True)[:4]
            with ThreadPoolExecutor(max_workers=4) as pool:
                errors.extend(e for e in pool.map(hydrate,targets) if e)
        if settings.get('web_search') and not sample_only:
            try:
                for row in research(settings,topic,now):
                    # Preserve a known feed's provenance/signals when search
                    # discovers the same announcement again.
                    if row['url'] not in candidates:candidates[row['url']]=row
            except Exception as error:errors.append(dict(source=topic+' · recherche élargie',error=type(error).__name__))
        rows = list(candidates.values())
        for row in rows:
            row.setdefault("signals", {})
            row.setdefault('radar',{})
            row["discussion_url"] = row["signals"].get("discussion_url", "")
            # Keep source facts and measured popularity visible to the editor.
            row["excerpt"] = json.dumps(dict(article=row["excerpt"], public_signals=row["signals"], radar=row['radar'],evidence=row["evidence"],
                caveat="HN measures this community only; popularity is not proof of importance or market impact."), ensure_ascii=False)
        rows.sort(key=priority,reverse=True)
        projects=[r for r in rows if r['evidence']=='public repository snapshot'][:2]
        news=[r for r in rows if r['evidence']!='public repository snapshot']
        result.append(projects+news[:10-len(projects)])
    # Round-robin preserves all three topics inside the 30-source model budget.
    rows = [rows[i] for i in range(10) for rows in result if i < len(rows)]
    preferred = {}
    for row in rows:
        if row['url'] not in preferred or row['evidence'].startswith('dated feed'):
            preferred[row['url']] = row
    return [row for row in rows if preferred[row['url']] is row], [dict(source=s,error=e) for s,e in dict.fromkeys((e['source'],e['error']) for e in errors)]


def validate_items(store, items):
    topics = [store.source_detail(item["source_id"]).get("topic") for item in items]
    if any(topic not in TOPICS for topic in topics) or len(set(topics)) != len(topics):
        raise ValueError("select at most one sourced event per trend topic")
    for item in items:
        kind=item.get('kind','news')
        if kind not in KINDS or len(item.get('action',''))>180:raise ValueError('invalid trend kind or action')
        source=store.source_detail(item['source_id'])
        if source.get('excerpt'):
            facts=json.loads(source['excerpt'])
            if not str(facts.get('article','')).strip():raise ValueError('trend article text is missing; select a verified source')
        if kind=='opportunity' and not item.get('action','').strip():raise ValueError('trend opportunity requires a concrete reading or experiment')
