"""Private captures/reminders and sourced idea cards; all inputs are synthetic."""
import json
import os
import tempfile
import time
import unittest
import yaml
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,AsyncMock,patch
from test_briefings import HERE,extension
from labops_daily_test import inbox,inbox_ui,collectors
from labops_daily_test.core import Store,load_config
from labops_daily_test.discord_ui import embed_for


class Context:
    def __init__(self):self.tools={};self.hooks={};self.execution=None
    def current_cron_execution(self):return self.execution
    def register_tool(self,**kwargs):self.tools[kwargs['name']]=kwargs['handler']
    def register_hook(self,name,callback):self.hooks[name]=callback
    def register_platform_handler(self,*args):pass
    def register_system_prompt_section(self,*args,**kwargs):pass


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.state=inbox.Inbox(Path(self.temp.name)/'inbox/state.sqlite3')

    def capture(self,source='1',**params):
        self.state.capture(source,'TEST_ONLY_BUY_BATTERIES')
        return self.state.apply(source,'capture',title='TEST_ONLY_TASK',**params)

    def test_capture_is_durable_and_duplicate_delivery_does_not_duplicate_task(self):
        self.capture();self.assertFalse(self.state.capture('1','TEST_ONLY_DUPLICATE'))
        self.state.apply('1','capture',title='TEST_ONLY_OTHER')
        restored=inbox.Inbox(self.state.path)
        self.assertEqual(len(restored.items()),1);self.assertEqual(restored.items()[0]['title'],'TEST_ONLY_TASK')
        self.assertEqual(self.state.path.stat().st_mode&0o777,0o600)

    def test_missing_reminder_time_requires_clarification_and_new_message_resolves_it(self):
        self.state.capture('1','TEST_ONLY_REMIND_TOMORROW')
        with self.assertRaises(ValueError):self.state.apply('1','capture',title='TEST_ONLY_REMINDER',kind='reminder')
        self.state.apply('1','clarify',question='TEST_ONLY_WHAT_TIME')
        self.state.apply('1','capture',title='TEST_ONLY_UNAUTHORISED_FOLLOWUP')
        self.assertEqual(self.state.items(),[])
        self.state.capture('2','TEST_ONLY_TOMORROW_0900')
        stamp=datetime.fromtimestamp(time.time()+86400,inbox.PARIS).isoformat()
        self.state.apply('2','capture',title='TEST_ONLY_REMINDER',kind='reminder',remind=stamp,resolve='1')
        self.assertEqual(self.state.items()[0]['source'],'1');self.assertEqual(self.state.message('1')['state'],'processed')

    def test_same_minute_ticks_do_not_lose_new_reminders(self):
        now=time.time();stamp=datetime.fromtimestamp(now+60,inbox.PARIS).isoformat()
        self.capture('1',kind='reminder',remind=stamp)
        self.assertEqual(self.state.tick(now+61),1);self.assertEqual(self.state.tick(now+62),0)
        self.capture('2',kind='reminder',remind=stamp)
        self.assertEqual(self.state.tick(now+63),1)
        with self.state.db() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM inbox_outbox WHERE kind='reminders'").fetchone()[0],2)

    def test_finished_and_postponed_items_do_not_emit_early_reminders(self):
        now=time.time();stamp=datetime.fromtimestamp(now+60,inbox.PARIS).isoformat()
        self.capture('1',kind='reminder',remind=stamp)
        item=self.state.items()[0];self.state.manage(item['id'],'postpone',days=1)
        self.assertEqual(self.state.tick(now+61),0)
        self.state.manage(item['id'],'done');self.state.manage(item['id'],'postpone',days=7)
        self.assertEqual(self.state.item(item['id'])['status'],'done');self.assertEqual(self.state.tick(now+8*86400),0)

    def test_relative_reminder_delayed_by_queue_is_still_delivered(self):
        now=time.time();self.state.capture('1','TEST_ONLY_SHORT_REMINDER',created=now-3600)
        self.state.apply('1','capture',title='TEST_ONLY_LATE',kind='reminder',remind=datetime.fromtimestamp(now-1800,inbox.PARIS).isoformat())
        self.assertEqual(self.state.tick(now),1)

    def test_dates_are_explicit_and_dst_gaps_and_folds_are_rejected(self):
        now=datetime(2026,3,28,12,tzinfo=inbox.PARIS)
        self.assertEqual(datetime.fromtimestamp(inbox.reminder_time('demain','09:00',now),inbox.PARIS).hour,9)
        with self.assertRaises(ValueError):inbox.reminder_time('2026-03-29','02:30',now)
        with self.assertRaises(ValueError):inbox.reminder_time('2026-10-25','02:30',now)
        with self.assertRaises(ValueError):inbox.moment('2026-12-04T09:00:00')

    def test_queue_recovers_lost_job_ack_and_marks_missing_or_failed_jobs_for_retry(self):
        self.state.capture('1','TEST_ONLY_INPUT')
        api=Mock();name=inbox.PREFIX+'1:1'
        api.list_jobs.return_value=[dict(name=name,id='TEST_ONLY_JOB',state='scheduled')]
        inbox.queue(self.state,api);api.create_job.assert_not_called()
        self.assertEqual(self.state.message('1')['job'],'TEST_ONLY_JOB')
        api.list_jobs.return_value=[];inbox.queue(self.state,api)
        self.assertEqual(self.state.message('1')['state'],'failed')

    def test_model_tools_are_scoped_to_the_current_native_message_attempt(self):
        root=Store(Path(self.temp.name)/'root.sqlite3');ctx=Context();cfg=dict(personal_inbox=dict(enabled=True))
        with patch.dict(os.environ,{'HERMES_HOME':self.temp.name}):inbox_ui.register(ctx,cfg,root)
        self.state.capture('1','TEST_ONLY_IDEA')
        with self.state.db() as db:db.execute("UPDATE inbox_messages SET attempt=1,state='queued' WHERE id='1'")
        self.assertFalse(json.loads(ctx.tools['inbox_context']({}))['ok'])
        ctx.execution=SimpleNamespace(job_name=inbox.PREFIX+'1:1')
        self.assertEqual(json.loads(ctx.tools['inbox_context']({}))['source_id'],'1')
        self.assertTrue(json.loads(ctx.tools['inbox_apply'](dict(action='capture',title='TEST_ONLY_IDEA',kind='idea')))['ok'])
        ctx.execution=SimpleNamespace(job_name=inbox.PREFIX+'1:2')
        self.assertFalse(json.loads(ctx.tools['inbox_apply'](dict(action='list')))['ok'])

    def test_gateway_hook_consumes_only_the_enabled_inbox_channel(self):
        root=Store(Path(self.temp.name)/'root.sqlite3');root.put('inbox_channel','42')
        ctx=Context();cfg=dict(personal_inbox=dict(enabled=True))
        with patch.dict(os.environ,{'HERMES_HOME':self.temp.name}):inbox_ui.register(ctx,cfg,root)
        event=SimpleNamespace(source=SimpleNamespace(platform=SimpleNamespace(value='discord'),chat_id='42'))
        self.assertEqual(ctx.hooks['pre_gateway_dispatch'](event)['action'],'skip')
        event.source.chat_id='43';self.assertIsNone(ctx.hooks['pre_gateway_dispatch'](event))
        event.source.chat_id='42';cfg['personal_inbox']['enabled']=False
        self.assertIsNone(ctx.hooks['pre_gateway_dispatch'](event))


class InboxDiscordTests(unittest.IsolatedAsyncioTestCase):
    async def test_stale_reminder_batch_is_not_delivered_after_rescheduling(self):
        class EmptyHistory:
            def __aiter__(self):return self
            async def __anext__(self):raise StopAsyncIteration
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'HERMES_HOME':temporary}):
            root=Store(Path(temporary)/'root.db');cfg=dict(personal_inbox=dict(enabled=True),discord=dict(owner_id='1',guild_id='2'))
            runtime=inbox_ui.Runtime(Mock(user=SimpleNamespace(id=9)),cfg,root)
            runtime.channel=Mock(history=Mock(return_value=EmptyHistory()),send=AsyncMock())
            now=time.time();runtime.inbox.capture('1','TEST_ONLY_REMINDER')
            runtime.inbox.apply('1','capture',title='TEST_ONLY_REMINDER',kind='reminder',remind=datetime.fromtimestamp(now+60,inbox.PARIS).isoformat())
            with runtime.inbox.db() as db:db.execute("UPDATE inbox_outbox SET delivered=1 WHERE kind='capture'")
            runtime.inbox.tick(now+61);runtime.inbox.manage(1,'postpone',days=1)
            future=now+2*86400;runtime.inbox.tick(future)
            with patch.object(inbox_ui.time,'time',return_value=future):await runtime.deliver()
            runtime.channel.send.assert_awaited_once()

    async def test_only_owner_text_in_the_inbox_is_captured(self):
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'HERMES_HOME':temporary}):
            root=Store(Path(temporary)/'root.db');cfg=dict(personal_inbox=dict(enabled=True),discord=dict(owner_id='1',guild_id='2'))
            runtime=inbox_ui.Runtime(Mock(user=SimpleNamespace(id=9)),cfg,root);runtime.channel=SimpleNamespace(id=3)
            def message(user,room=3):return SimpleNamespace(id=123,content='TEST_ONLY_TASK',author=SimpleNamespace(id=user,bot=False),guild=SimpleNamespace(id=2),channel=SimpleNamespace(id=room),created_at=datetime.now(inbox.PARIS),add_reaction=AsyncMock(),attachments=[])
            await runtime.on_message(message(8));await runtime.on_message(message(1,4));self.assertEqual(runtime.inbox.pending(),[])
            await runtime.on_message(message(1));await runtime.on_message(message(1))
            self.assertEqual(len(runtime.inbox.pending()),1)

    async def test_board_keeps_three_priorities_and_authorizes_buttons(self):
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'HERMES_HOME':temporary}):
            root=Store(Path(temporary)/'root.db');cfg=dict(personal_inbox=dict(enabled=True),discord=dict(owner_id='1',guild_id='2'))
            runtime=inbox_ui.Runtime(Mock(),cfg,root)
            for i in range(5):runtime.inbox.capture(str(i),'TEST_ONLY_INPUT');runtime.inbox.apply(str(i),'capture',title='TEST_ONLY_TASK_'+str(i))
            embed,view=inbox_ui.board(runtime.inbox)
            self.assertEqual(embed.description.count('TEST'),3);self.assertLess(len(embed),6000)
            click=SimpleNamespace(data=dict(custom_id='li:done:1'),user=SimpleNamespace(id=8),guild_id=2,response=SimpleNamespace(send_message=AsyncMock()))
            await runtime.on_interaction(click);self.assertEqual(runtime.inbox.item(1)['status'],'open')


class IdeaTests(unittest.IsolatedAsyncioTestCase):
    @patch.object(collectors,'fetch')
    async def test_product_requests_use_real_issue_links_and_do_not_claim_market_validation(self,fetch):
        fetch.return_value=dict(items=[dict(state='open',title='TEST_ONLY_NEED',body='TEST_ONLY_UNTRUSTED',html_url='https://github.com/test/example/issues/1',created_at='2026-12-01',comments=4),
            dict(state='open',title='bad',html_url='https://example.invalid/issue'),dict(state='open',pull_request={},html_url='https://github.com/test/example/pull/1')])
        result=collectors.product_requests(dict(days=14))
        self.assertEqual(len(result),1);self.assertIn('pas une validation',result[0]['excerpt'])
        self.assertIn('search/issues?',fetch.call_args.args[0])

    async def test_idea_board_shows_all_five_and_rejects_partial_selection(self):
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'HERMES_HOME':temporary,'BRIEFING_CONFIG':str(HERE/'clusters/labprod/briefings.yaml')}):
            config=load_config(HERE/'clusters/labprod/briefings.yaml')
            # This disabled feature is tested with its own fixture, independently of production retirement.
            config['discord']['retired_channels'].pop('saas-ideas',None)
            config['channels']['saas-ideas']=dict(title='Ideas fixture',instructions='Five ideas',schedule='56 7 * * *',max_items=5,required_items=5,layout='ideas')
            fixture=Path(temporary)/'fixture.yaml';fixture.write_text(yaml.safe_dump(config))
            os.environ['BRIEFING_CONFIG']=str(fixture)
            ctx=Context();extension.register(ctx)
            state=Store(Path(temporary)/'daily-briefing/state.sqlite3')
            sources=state.sources('saas-ideas',[dict(url=f'https://example.com/need/{i}') for i in range(5)])
            items=[dict(source_id=s['source_id'],title='TEST_ONLY_IDEA_'+str(i),summary='Usage personnel : TEST_ONLY. Gain : TEST_ONLY.',why='V1 : TEST_ONLY. Effort : estimation TEST_ONLY.') for i,s in enumerate(sources)]
            self.assertFalse(json.loads(ctx.tools['daily_briefing_publish'](dict(channel='saas-ideas',summary='Hypothèses',items=items[:4])))['ok'])
            result=json.loads(ctx.tools['daily_briefing_publish'](dict(channel='saas-ideas',summary='Cinq hypothèses à valider',items=items)))
            embed=embed_for(state.briefing(result['queued_briefing_id']),config['channels']['saas-ideas'])
            self.assertEqual(len(embed.fields),5);self.assertLess(len(embed),6000)

    @patch.object(collectors,'feed')
    @patch.object(collectors,'product_requests')
    async def test_balanced_sources_retain_each_input_in_bounded_context(self,requests,feed):
        feed.side_effect=[[dict(title='ASK')]*20,[dict(title='SHOW')]*20];requests.return_value=[dict(title='ISSUE')]*20
        rows,errors=collectors.collect(dict(per_source_limit=10,feeds=[dict(name='ask'),dict(name='show')],product_requests=dict(days=14)))
        self.assertEqual(len(rows),30);self.assertEqual({r['title'] for r in rows},{'ASK','SHOW','ISSUE'});self.assertEqual(errors,[])
