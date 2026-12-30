"""Exact channel retirement and cron decommissioning without a live Discord call."""
import unittest
from unittest.mock import Mock, AsyncMock
import discord
from test_briefings import HERE, Store
from labops_daily_test.core import load_config, reconcile_jobs
from labops_daily_test.discord_ui import Runtime
from labops_daily_test.spotify_music import reconcile as reconcile_music
from labops_daily_test.inbox import reconcile as reconcile_inbox

class RetirementTests(unittest.IsolatedAsyncioTestCase):
    def test_only_requested_daily_channels_remain_and_all_removed_workers_pause(self):
        config = load_config(HERE/'clusters/labprod/briefings.yaml')
        self.assertEqual({k for k,v in config['channels'].items() if v.get('category', 'default') == 'default'}, {'trends', 'tech-discovery'})
        self.assertFalse(any(config[k]['enabled'] for k in ['spotify', 'music_briefing', 'personal_inbox']))
        jobs = [dict(id=str(i), name=n, enabled=True) for i,n in enumerate([
            'labops-daily:weather', 'labops-daily:singapore-jobs', 'labops-daily:saas-ideas',
            'labops-music:daily', 'labops-inbox:reminders', 'labops-inbox:message:pending:1'])]
        api = Mock(list_jobs=Mock(return_value=jobs))
        reconcile_jobs(config, api);reconcile_music(config, api);reconcile_inbox(config, api)
        paused = {call.args[0] for call in api.pause_job.call_args_list}
        self.assertEqual(paused, {job['id'] for job in jobs})

    async def test_feature_retirement_validates_entire_target_set_before_deleting(self):
        runtime = object.__new__(Runtime)
        runtime.config = dict(discord=dict(retired_features={
            'music_briefing':dict(channel_id='1', category_id='10', topic_prefix='labops-music:daily '),
            'personal_inbox':dict(channel_id='2', category_id='10', topic_prefix='labops-personal-inbox ')}),
            music_briefing=dict(enabled=False), personal_inbox=dict(enabled=False))
        music = Mock(spec=discord.TextChannel, id=1, category_id=10, topic='labops-music:daily · music', delete=AsyncMock())
        inbox = Mock(spec=discord.TextChannel, id=2, category_id=20, topic='labops-personal-inbox · inbox', delete=AsyncMock())
        guild = Mock(get_channel=Mock(side_effect={1:music, 2:inbox}.get))
        with self.assertRaises(ValueError):await runtime.retire_features(guild, {10,20})
        music.delete.assert_not_awaited();inbox.delete.assert_not_awaited()
        inbox.category_id = 10
        await runtime.retire_features(guild, {10})
        music.delete.assert_awaited_once();inbox.delete.assert_awaited_once()
