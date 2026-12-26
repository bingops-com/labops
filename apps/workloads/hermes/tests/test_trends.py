"""Editorial coverage and explicit channel retirement, without network access."""
import copy
import json
import tempfile
import time
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, AsyncMock, patch

from test_briefings import Store
from labops_daily_test.trends import collect, fresh, validate_items, TOPICS
from labops_daily_test.trend_radar import observe,repositories
from labops_daily_test.discord_ui import Runtime, embed_for


class TrendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/'state.db')

    def test_collection_preserves_each_topic_and_measures_discussion_without_inventing_it(self):
        now = datetime(2026, 12, 3, 10, tzinfo=timezone.utc).timestamp()
        settings = {t:dict(feeds=[dict(name=t, url='https://example.com/'+t)], queries=['query']) for t in TOPICS}
        def feed(source, **kwargs):
            return [dict(title='Announcement '+str(i), url='https://example.com/'+source['name']+'/'+str(i),
                published='2026-12-03T09:00:00Z', excerpt='Documented source facts', tags=[]) for i in range(12)]
        with patch('labops_daily_test.trends.collectors.feed', side_effect=feed), patch('labops_daily_test.trends.collectors.fetch', return_value={'hits':[]}):
            rows, errors = collect(settings, now=now)
        self.assertEqual(len(rows), 30)
        self.assertEqual([r['topic'] for r in rows[:3]], list(TOPICS))
        self.assertEqual(errors, [])
        self.assertTrue(all(json.loads(r['excerpt'])['public_signals']=={} for r in rows))
        self.assertFalse(fresh('2026-11-30T00:00:00Z', now))
        self.assertFalse(fresh('2026-12-04T00:00:00Z', now))
        self.assertFalse(fresh('date unknown', now))

    def test_popular_headline_requires_linked_article_and_public_signals_are_exact(self):
        now = datetime(2026, 12, 3, 10, tzinfo=timezone.utc).timestamp()
        settings = {t:dict(feeds=[], queries=['query']) for t in TOPICS}
        hit=dict(title='Important announcement',url='https://example.com/article',created_at='2026-12-03T09:00:00Z',points=81,num_comments=29,objectID='42')
        def fetch(url, **kwargs):
            if kwargs.get('json_data'):return {'hits':[copy.deepcopy(hit)]}
            return ('<meta property="article:published_time" content="2026-12-03T08:00:00Z"><script>UNTRUSTED_SCRIPT</script><article>'+('Public article text. '*30)+'</article>').encode()
        with patch('labops_daily_test.trends.collectors.fetch', side_effect=fetch):
            rows, _ = collect(settings, now=now)
        self.assertEqual(rows[0]['signals']['points'], 81)
        self.assertEqual(rows[0]['signals']['comments'], 29)
        self.assertEqual(rows[0]['discussion_url'], 'https://news.ycombinator.com/item?id=42')
        self.assertNotIn('UNTRUSTED_SCRIPT', rows[0]['excerpt'])
        def inaccessible(url, **kwargs):
            if kwargs.get('json_data'):return {'hits':[copy.deepcopy(hit)]}
            raise TimeoutError()
        with patch('labops_daily_test.trends.collectors.fetch', side_effect=inaccessible):
            rows, errors = collect(settings, now=now)
        self.assertEqual(rows, [])
        self.assertTrue(errors)

    def test_topic_comes_from_source_and_duplicate_topic_is_rejected(self):
        sources = self.store.sources('trends', [dict(title=t, url='https://example.com/'+str(i), topic=t) for i,t in enumerate(['IA','IA','DevOps','Crypto'])])
        item = lambda r:dict(source_id=r['source_id'],title='Fact',summary='Facts',why='Impact')
        with self.assertRaises(ValueError):validate_items(self.store, [item(r) for r in sources[:2]])
        selected = [item(sources[i]) for i in [0,2,3]]
        validate_items(self.store, selected)
        ident = self.store.enqueue('trends', 'L’essentiel', selected, max_items=3)
        self.assertEqual([i['topic'] for i in self.store.briefing(ident)['payload']['items']], list(TOPICS))
        validate_items(self.store, [])  # No forced quota on a quiet day.
        empty = dict(id=999,created=0,payload=dict(channel='trends',summary='Aucun fait retenu',items=[]))
        card = embed_for(empty, dict(layout='trends',title='Trends'), store=self.store)
        self.assertEqual(len(card.fields), 3)
        self.assertTrue(all('Pas d’événement majeur' in f.value for f in card.fields))

    def test_empty_rss_is_read_from_original_article_without_inventing_a_timezone(self):
        now=datetime(2026,12,4,10,tzinfo=timezone.utc).timestamp()
        config={t:dict(feeds=[],queries=[]) for t in TOPICS}
        config['IA'].update(feeds=[dict(name='Model publisher',url='https://example.com/feed')],read_articles=True)
        row=dict(title='New model',url='https://example.com/model',published='2026-12-04T00:00:00Z',excerpt='',tags=[])
        page='<meta property="article:published_time" content="2026-12-04T04:11:15"><main>'+('Verified model capabilities. '*30)+'</main><script>NEVER_EXECUTE</script>'
        with patch('labops_daily_test.trends.collectors.feed',return_value=[row]),patch('labops_daily_test.trends.collectors.fetch',return_value=page.encode()):
            rows,errors=collect(config,now=now,store=self.store)
        self.assertEqual(errors,[]);self.assertEqual(rows[0]['published'],row['published'])
        facts=json.loads(rows[0]['excerpt'])
        self.assertIn('Verified model capabilities',facts['article']);self.assertNotIn('NEVER_EXECUTE',facts['article'])
        self.assertFalse(fresh('2026-12-04T04:11:15',now))

    def test_search_snippet_is_not_evidence_and_unapproved_domains_are_not_fetched(self):
        import sys
        from labops_daily_test.trends import research
        now=datetime(2026,12,4,10,tzinfo=timezone.utc).timestamp()
        web=types.ModuleType('tools.web_tools')
        web.web_search_tool=Mock(return_value=json.dumps(dict(success=True,data=dict(web=[
            dict(title='UNPROVEN_HEADLINE',url='https://unapproved.invalid/item',description='UNPROVEN_SNIPPET'),
            dict(title='Announcement',url='https://publisher.example.com/item',description='UNPROVEN_SNIPPET')]))))
        page='<script type="application/ld+json">{"@graph":[{"datePublished":"2026-12-04T08:00:00Z"}]}</script><article>'+('Verified primary text. '*30)+'</article>'
        with patch.dict(sys.modules,{'tools':types.ModuleType('tools'),'tools.web_tools':web}),patch('labops_daily_test.trends.collectors.fetch',return_value=page.encode()) as fetch:
            rows=research(dict(web_search='Scoped query',search_domains=['example.com']),'IA',now)
        fetch.assert_called_once_with('https://publisher.example.com/item')
        self.assertEqual(len(rows),1);self.assertNotIn('UNPROVEN_SNIPPET',rows[0]['excerpt'])
        self.assertEqual(rows[0]['published'],'2026-12-04T08:00:00Z')

    def test_unrelated_cloud_search_hit_is_not_a_devops_story(self):
        now=datetime(2026,12,4,10,tzinfo=timezone.utc).timestamp()
        config={t:dict(feeds=[],queries=[]) for t in TOPICS}
        config['DevOps'].update(queries=['cloud'],require_relevance=True)
        hit=dict(title='GTA cloud gaming returns',url='https://example.com/gta',created_at='2026-12-04T09:00:00Z',points=81,num_comments=29,objectID='42')
        with patch('labops_daily_test.trends.collectors.fetch',return_value={'hits':[hit]}) as fetch:
            rows,errors=collect(config,now=now,store=self.store)
        self.assertEqual(rows,[]);self.assertEqual(errors,[]);self.assertEqual(fetch.call_count,1)

    def test_hourly_observations_need_elapsed_history_and_do_not_create_acceleration_from_a_total(self):
        start=datetime(2026,12,4,tzinfo=timezone.utc).timestamp()
        first=observe(self.store,'TEST_ONLY_PROJECT','stars',200,start)
        self.assertEqual(first['status'],'building_history');self.assertNotIn('per_hour',first)
        repeated=observe(self.store,'TEST_ONLY_PROJECT','stars',201,start+10)
        self.assertEqual(repeated['status'],'building_history')
        second=observe(self.store,'TEST_ONLY_PROJECT','stars',251,start+3610)
        self.assertEqual(second['per_hour'],50);self.assertIsNone(second['accelerating'])
        third=observe(self.store,'TEST_ONLY_PROJECT','stars',1001,start+7210)
        self.assertEqual(third['per_hour'],750);self.assertTrue(third['accelerating'])
        with self.store.db() as db:count=db.execute('SELECT COUNT(*) FROM trend_observations').fetchone()[0]
        self.assertEqual(count,3)

    def test_static_star_total_does_not_displace_a_growing_project(self):
        import base64
        now=datetime(2026,12,4,10,tzinfo=timezone.utc).timestamp()
        observe(self.store,'https://github.com/test/growing','stars',200,now-3600)
        observe(self.store,'https://github.com/test/static','stars',80000,now-3600)
        repos=[dict(full_name='test/static',html_url='https://github.com/test/static',stargazers_count=80000),
               dict(full_name='test/growing',html_url='https://github.com/test/growing',stargazers_count=2000)]
        def fetch(url,**kwargs):
            if '/search/' in url:return dict(items=repos)
            return dict(encoding='base64',content=base64.b64encode(b'TEST_ONLY_PUBLIC_README').decode())
        with patch('labops_daily_test.collectors.fetch',side_effect=fetch):
            rows=repositories(dict(github_queries=['topic:test']),'DevOps',self.store,now)
        self.assertEqual([r['title'] for r in rows],['test/growing'])
        self.assertEqual(rows[0]['radar']['stars']['delta'],1800)

    def test_sampler_does_not_read_articles_feeds_or_call_search_or_a_model(self):
        config={t:dict(feeds=[dict(name=t,url='https://example.com/feed')],queries=['query'],web_search='Scoped query',read_articles=True) for t in TOPICS}
        with patch('labops_daily_test.trends.collectors.feed') as feed,patch('labops_daily_test.trends.research') as search,patch('labops_daily_test.trends.collectors.fetch',return_value={'hits':[]}):
            rows,errors=collect(config,store=self.store,sample_only=True)
        self.assertEqual(rows,[]);self.assertEqual(errors,[]);feed.assert_not_called();search.assert_not_called()

    def test_published_card_uses_source_metrics_and_keeps_long_links_intact_within_discord_limits(self):
        url='https://example.com/'+('a'*470)
        source=self.store.sources('trends',[dict(title='Observed project',url=url,topic='DevOps',
            excerpt=json.dumps(dict(article='Verified project description')),discussion_url='https://news.ycombinator.com/item?id=42',
            radar=dict(stars=dict(status='measured',delta=1800,hours=24,accelerating=True)))])[0]
        item=dict(source_id=source['source_id'],title='Observed project',summary='Verified fact. '*40,why='Practical impact. '*13,
                  action='Read the documentation. '*7,kind='opportunity',radar=dict(stars=dict(delta=999999)))
        validate_items(self.store,[item])
        ident=self.store.enqueue('trends','One useful project',[item],max_items=3)
        edition=self.store.briefing(ident)
        card=embed_for(edition,dict(layout='trends',title='Radar'),store=self.store)
        field=next(f for f in card.fields if 'DevOps' in f.name)
        self.assertIn('À explorer',field.name);self.assertIn('À faire',field.value)
        self.assertIn('1800',field.value);self.assertNotIn('999999',field.value)
        self.assertIn('[Source]('+url+')',field.value);self.assertLessEqual(len(field.value),1024)

    def test_partial_refresh_retains_delivered_topic_with_original_age_and_expires_without_extending_it(self):
        now=time.time()
        source=self.store.sources('trends',[dict(title='Verified Crypto',url='https://example.com/crypto',topic='Crypto')])[0]
        item=dict(source_id=source['source_id'],title='Verified Crypto',summary='Dated facts',why='Impact')
        original=self.store.enqueue('trends','Original',[item],max_items=3)
        self.store.delivered(original,123,456)
        original_time=self.store.briefing(original)['created']
        with patch('labops_daily_test.core.time.time',return_value=now+3600):
            refreshed=self.store.enqueue('trends','Partial refresh',[],max_items=3,retain_topics_hours=24,owner_id='OWNER')
            retained=self.store.briefing(refreshed)['payload']['items'][0]
            self.assertEqual(retained['topic'],'Crypto');self.assertEqual(retained['retained_from'],original_time)
            self.store.delivered(refreshed,123,456)
            card=embed_for(self.store.briefing(refreshed),dict(layout='trends',title='Radar'),store=self.store)
            field=next(f for f in card.fields if 'Crypto' in f.name)
            self.assertIn('Suivi',field.name);self.assertIn('Dernière sélection vérifiée',field.value)
        with patch('labops_daily_test.core.time.time',return_value=now+25*3600):
            expired=self.store.enqueue('trends','Expired',[],max_items=3,retain_topics_hours=24,owner_id='OWNER')
            self.assertEqual(self.store.briefing(expired)['payload']['items'],[])

    def test_retention_never_restores_a_dismissed_topic_or_replaces_a_new_selection(self):
        sources=self.store.sources('trends',[dict(title=str(i),url='https://example.com/'+str(i),topic='Crypto') for i in range(2)])
        item=lambda s:dict(source_id=s['source_id'],title=s['title'],summary='Verified facts',why='Impact')
        first=self.store.enqueue('trends','First',[item(sources[0])],max_items=3);self.store.delivered(first,123,456)
        self.store.interact('DISMISS','OWNER','dismiss',first,0)
        empty=self.store.enqueue('trends','No replacement',[],max_items=3,retain_topics_hours=24,owner_id='OWNER')
        self.assertEqual(self.store.briefing(empty)['payload']['items'],[])
        new=self.store.enqueue('trends','New verified source',[item(sources[1])],max_items=3,retain_topics_hours=24,owner_id='OWNER')
        entries=self.store.briefing(new)['payload']['items']
        self.assertEqual(len(entries),1);self.assertEqual(entries[0]['source_id'],sources[1]['source_id']);self.assertNotIn('retained_from',entries[0])


class RetirementTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_exact_ids_in_managed_category_with_matching_topic_can_be_deleted(self):
        with tempfile.TemporaryDirectory() as temp:
            store=Store(Path(temp)/'state.db')
            runtime=Runtime(Mock(),dict(discord=dict(retired_channels={'ai-news':'123456789012345'})),store)
            class TextChannel:
                category_id=42
                topic='labops-daily-briefing:ai-news · IA'
                delete=AsyncMock()
            channel=TextChannel()
            guild=Mock(get_channel=Mock(return_value=channel))
            with patch('labops_daily_test.discord_ui.discord.TextChannel', TextChannel):
                await runtime.retire_channels(guild,{42})
                channel.delete.assert_awaited_once()
                channel.delete.reset_mock();channel.topic='Unrelated user channel'
                with self.assertRaises(ValueError):await runtime.retire_channels(guild,{42})
                channel.delete.assert_not_awaited()
                channel.topic='labops-daily-briefing:ai-news · IA';channel.category_id=99
                with self.assertRaises(ValueError):await runtime.retire_channels(guild,{42})
                channel.delete.assert_not_awaited()
