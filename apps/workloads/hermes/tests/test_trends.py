"""Editorial coverage and explicit channel retirement, without network access."""
import copy
import json
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, AsyncMock, patch

from test_briefings import Store
from labops_daily_test.trends import collect, fresh, validate_items, TOPICS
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
