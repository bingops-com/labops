"""Incident transport, authorization, retries and review boundaries; no external calls."""
import asyncio
import base64
import copy
import hashlib
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from test_briefings import Store, load_script, HERE
from labops_daily_test.incidents import Incidents, normalize, start_receiver
from labops_daily_test.production_ui import ProductionRuntime, incident_card, repair_run_card, register, incident_snapshot, notice_kind
from labops_daily_test.repository import Repository, allowed_path, readable_path


def alert(status="firing"):
    return dict(status=status, groupLabels=dict(alertname="ExampleDown", cluster="labprod", namespace="example", severity="critical"),
                alerts=[dict(status=status, fingerprint="example", startsAt="2026-12-02T10:00:00Z", endsAt="2026-12-02T12:00:00Z",
                             labels=dict(alertname="ExampleDown", password="EXCLUDED_TEST_DATA"),
                             annotations=dict(summary="Example unavailable", description="Observe before changing configuration.", runbook_url="https://example.com/runbook"))])


class IntakeTests(unittest.TestCase):
    def test_alertmanager_routes_use_bot_intake_with_dedicated_auth(self):
        import yaml
        app = yaml.safe_load((HERE.parents[1]/"gitops/clusters/labprod/monitoring.yaml").read_text())
        manifest = next(m for m in app["spec"]["source"]["helm"]["valuesObject"]["extraManifests"] if m["kind"] == "AlertmanagerConfig")
        spec = manifest["spec"]
        self.assertEqual(spec["route"]["groupBy"], ["cluster", "namespace", "alertname", "severity"])
        self.assertEqual(spec["route"]["groupWait"], "30s")
        self.assertEqual(len(spec["inhibitRules"]), 2)
        receivers = [r for r in spec["receivers"] if r["name"] != "null"]
        self.assertEqual(len(receivers), 3)
        for receiver in receivers:
            self.assertNotIn("discordConfigs", receiver)
            config = receiver["webhookConfigs"][0]
            self.assertTrue(config["sendResolved"])
            self.assertEqual(config["maxAlerts"], 20)
            self.assertEqual(config["httpConfig"]["authorization"]["credentials"], dict(name="observability-hermes", key="token"))
            self.assertEqual(config["url"], "http://hermes-alerts.hermes.svc.cluster.local:8788/alertmanager/"+receiver["name"].removeprefix("discord-"))

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/"state.db")
        self.incidents = Incidents(self.store)

    def test_authenticated_http_ack_follows_durable_commit(self):
        token = "TEST_ONLY_NOT_A_REAL_RELAY_CREDENTIAL_123456789"
        server = start_receiver(self.incidents, token, port=0, host="127.0.0.1")
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(payload, authorization=None, path="/alertmanager/critical"):
            raw = json.dumps(payload).encode()
            headers = dict(Authorization=authorization or "Bearer "+token)
            req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}"+path, data=raw, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                return error.code

        self.assertEqual(request(alert(), "Bearer INVALID_TEST_ONLY"), 401)
        self.assertEqual(request(alert(), path="/unrelated"), 404)
        self.assertEqual(request(dict(status="firing")), 400)
        self.assertEqual(self.incidents.pending(), [])
        self.assertEqual(request(alert()), 200)
        saved = Incidents(Store(self.store.path)).pending()
        self.assertEqual(len(saved), 1)
        self.assertNotIn("password", saved[0]["payload"]["alerts"][0]["labels"])
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/metrics", timeout=5) as response:
            metrics=response.read().decode()
        self.assertIn('hermes_discord_pending_incidents 1', metrics)
        self.assertNotIn('EXCLUDED_TEST_DATA', metrics)

    def test_retries_renewals_and_resolution_during_send_are_not_lost(self):
        ident = self.incidents.accept("critical", alert())
        sent = self.incidents.get(ident)
        repeat = alert(); repeat["alerts"][0]["endsAt"] = "2026-12-02T13:00:00Z"
        self.incidents.accept("critical", repeat)
        with self.store.db() as db:
            self.assertEqual(db.execute("select count(*) from production_events").fetchone()[0], 1)
        self.incidents.accept("critical", alert("resolved"))
        self.incidents.delivered(sent, "111", "222")
        pending = self.incidents.pending()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["payload"]["status"], "resolved")
        self.incidents.delivered(pending[0], "111", "222")
        self.assertEqual(self.incidents.pending(), [])
        self.incidents.attach_agent(ident, 1, "333", "job")
        self.incidents.accept("critical", alert())
        reopened = self.incidents.get(ident)
        self.assertEqual(reopened["cycle"], 2)
        self.assertIsNone(reopened["message_id"])
        self.assertIsNone(reopened["thread_id"])

    def test_metrics_and_source_receipt_do_not_expose_alert_contents(self):
        ident = self.incidents.accept("critical", alert())
        before = self.incidents.get(ident)
        with patch('labops_daily_test.incidents.time.time', return_value=before['last_received']+60):
            self.incidents.accept('critical', alert())
        self.assertEqual(self.incidents.get(ident)['last_received'], before['last_received']+60)
        self.assertEqual(self.incidents.get(ident)['updated'], before['updated'])
        self.store.put('production_health', dict(ok=True, last_tick=123))
        metrics = self.incidents.metrics()
        self.assertIn('hermes_discord_pending_incidents 1', metrics)
        self.assertIn('hermes_production_heartbeat_timestamp_seconds 123', metrics)
        self.assertNotIn('EXCLUDED_TEST_DATA', metrics)
        self.assertNotIn('ExampleDown', metrics)
        from labops_daily_test.collectors import tracked_incidents
        tracked=tracked_incidents(self.store.path)
        self.assertTrue(tracked['available'])
        self.assertEqual((tracked['groups'], tracked['alerts']), (1,1))
        self.assertNotIn('EXCLUDED_TEST_DATA', json.dumps(tracked))
        self.assertFalse(tracked_incidents(Path(self.temp.name)/'absent.db')['available'])

    def test_notification_policy_ignores_renewals_and_reminds_daily_in_paris(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        def stamp(value):return datetime.fromisoformat(value).replace(tzinfo=ZoneInfo('Europe/Paris')).timestamp()
        ident = self.incidents.accept('infrastructure', alert())
        incident = self.incidents.get(ident)
        incident['last_received'] = stamp('2026-12-03T07:59:00')
        checkpoint = dict(snapshot=incident_snapshot(incident), last_sent=stamp('2026-12-02T15:00:00'))
        self.assertIsNone(notice_kind(incident, checkpoint, {}, stamp('2026-12-03T07:59:00')))
        self.assertEqual(notice_kind(incident, checkpoint, {}, stamp('2026-12-03T08:00:00')), 'reminder')
        self.assertIsNone(notice_kind(incident, checkpoint, {}, stamp('2026-12-04T08:00:00')))  # Stale source.
        incident['payload']['status'] = 'resolved'
        self.assertEqual(notice_kind(incident, checkpoint, {}, checkpoint['last_sent']+1), 'resolved')

    def test_critical_reminder_and_membership_change_are_bounded(self):
        ident=self.incidents.accept('critical',alert())
        incident=self.incidents.get(ident)
        checkpoint=dict(snapshot=incident_snapshot(incident),last_sent=incident['last_received'])
        start=checkpoint['last_sent']
        self.assertIsNone(notice_kind(incident,checkpoint,{},start+7199))
        self.assertEqual(notice_kind(incident,checkpoint,{},start+7200),'reminder')
        incident['payload']['alerts'][0]['labels']['job_name']='new-target'
        self.assertIsNone(notice_kind(incident,checkpoint,{},start+299))
        self.assertEqual(notice_kind(incident,checkpoint,{},start+300),'changed')

    def test_orphan_resolutions_invalid_groups_and_unsafe_links(self):
        self.incidents.accept("critical", alert("resolved"))
        self.assertEqual(self.incidents.pending(), [])
        bad = alert(); bad["alerts"] *= 21
        with self.assertRaises(ValueError):
            normalize("critical", bad)
        bad = alert(); bad["alerts"][0]["annotations"]["runbook_url"] = "https://credential@example.com"
        self.assertEqual(normalize("critical", bad)[1]["alerts"][0]["runbook"], "")


class ProductionUiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/"state.db")
        self.config = dict(discord=dict(owner_id="111111111111111", guild_id="222222222222222"),
                           production=dict(channels=dict(critical="777"), remediation=dict(enabled=True)),
                           channels={"labops-status":dict(cluster=dict(endpoint="https://example.invalid"))})
        self.bot = Mock(user=Mock(id=42))
        self.runtime = ProductionRuntime(self.bot, self.config, self.store)
        self.ident = self.runtime.incidents.accept("critical", alert())

    async def test_only_owner_can_start_agent_or_publish_proposal(self):
        interaction = Mock(data=dict(custom_id=f"lpi:agent:{self.ident}:1"), user=Mock(id=9), guild_id=222222222222222,
                           response=Mock(send_message=AsyncMock(), defer=AsyncMock()))
        self.runtime.start_agent = AsyncMock()
        await self.runtime.on_interaction(interaction)
        interaction.response.send_message.assert_awaited_once()
        interaction.response.defer.assert_not_awaited()
        self.runtime.start_agent.assert_not_awaited()

    async def test_resolved_or_previous_episode_button_does_not_launch_agent(self):
        self.runtime.incidents.accept("critical", alert("resolved"))
        interaction = Mock(data=dict(custom_id=f"lpi:agent:{self.ident}:1"), user=Mock(id=111111111111111), guild_id=222222222222222,
                           response=Mock(defer=AsyncMock()), followup=Mock(send=AsyncMock()))
        self.runtime.start_agent = AsyncMock()
        await self.runtime.on_interaction(interaction)
        self.runtime.start_agent.assert_not_awaited()
        self.runtime.incidents.accept("critical", alert())
        await self.runtime.on_interaction(interaction)
        self.runtime.start_agent.assert_not_awaited()

    async def test_agent_is_a_single_native_owner_requested_repair_job(self):
        incident = self.runtime.incidents.get(self.ident)
        self.runtime.incidents.delivered(incident, 777, 888)
        thread = Mock(id=333, archived=False, send=AsyncMock())
        channel = Mock(threads=[], create_thread=AsyncMock(return_value=thread))
        self.bot.get_channel.side_effect = lambda ident: {777:channel, 333:thread}.get(ident)
        self.runtime.recover = AsyncMock(return_value=None)
        jobs = Mock(list_jobs=Mock(return_value=[]), create_job=Mock(return_value=dict(id="native-job")))
        with patch.dict("sys.modules", {"cron":types.SimpleNamespace(jobs=jobs)}):
            grant = self.runtime.remediator.grant(self.ident, 1, "test-click", self.config["discord"]["owner_id"])
            await self.runtime.start_agent(self.runtime.incidents.get(self.ident), grant)
            await self.runtime.start_agent(self.runtime.incidents.get(self.ident), grant)
        jobs.create_job.assert_called_once()
        kwargs = jobs.create_job.call_args.kwargs
        self.assertEqual(kwargs["enabled_toolsets"], ["production_agent"])
        self.assertEqual(kwargs["deliver"], "discord:333")
        self.assertEqual(kwargs["repeat"], 1)
        self.assertNotIn("grace_minutes",kwargs)
        self.assertFalse(kwargs["wrap_response"])
        self.assertEqual(self.store.get("incident-thread:333"), dict(incident_id=self.ident, cycle=1, grant_id="test-click"))

    async def test_completed_native_job_repaints_old_running_card_as_failed_once(self):
        import time
        grant=self.runtime.remediator.grant(self.ident,1,"finished-click",self.config["discord"]["owner_id"])
        self.runtime.incidents.attach_agent(self.ident,1,333,"completed-job")
        with self.store.db() as db:
            db.execute("INSERT INTO production_repairs VALUES(?,?,?,?,?,?,?)",("operation",grant,"controller","{}","failed","{}",time.time()))
        thread=Mock(id=333)
        self.bot.get_channel.return_value=thread
        message=Mock(id=444,edit=AsyncMock())
        self.runtime.recover=AsyncMock(return_value=message)
        native=dict(id="completed-job",name=f"labops-incident:{self.ident}:1:{grant}",state="completed")
        jobs=Mock(list_jobs=Mock(return_value=[native]))
        with patch.dict("sys.modules",{"cron":types.SimpleNamespace(jobs=jobs)}):
            await self.runtime.refresh_runs();await self.runtime.refresh_runs()
            message.edit.assert_awaited_once()
            card=message.edit.call_args.kwargs["embed"]
            self.assertEqual(card.title,"Échec de la tentative")
            self.assertEqual(card.fields[0].value,"Toujours active")
            self.runtime.incidents.accept("critical",alert("resolved"))
            await self.runtime.refresh_runs()
        self.assertEqual(message.edit.await_count,2)
        self.assertEqual(message.edit.call_args.kwargs["embed"].title,"Échec de la tentative")
        self.assertEqual(message.edit.call_args.kwargs["embed"].fields[0].value,"Résolue par la source")

    async def test_run_card_distinguishes_verified_success_incomplete_and_expiry(self):
        grant=dict(id="click",incident_id=self.ident,cycle=1,expires=100)
        def card(state,operations,now=0):return repair_run_card(grant,dict(state=state),operations,"firing",now=now)
        self.assertEqual(card("completed",["succeeded"])[1],"succeeded")
        self.assertEqual(card("completed",["waiting_backup"])[1],"unverified")
        self.assertEqual(card("completed",[])[1],"diagnosed")
        self.assertEqual(card("error",[])[1],"stopped")
        self.assertEqual(card("scheduled",[],now=101)[1],"expired")
        self.assertEqual(card("completed",["failed"],now=101)[1],"failed")

    async def test_bot_reuses_only_its_own_incident_message(self):
        incident = self.runtime.incidents.get(self.ident)
        embed, view = incident_card(incident)
        existing = Mock(id=888, author=self.bot.user, embeds=[embed], edit=AsyncMock())
        self.runtime.incidents.delivered(incident, 777, 888)
        channel = Mock(id=777, fetch_message=AsyncMock(return_value=existing), send=AsyncMock())
        self.bot.get_channel.return_value = channel
        await self.runtime.publish(self.runtime.incidents.get(self.ident))
        existing.edit.assert_awaited_once(); channel.send.assert_not_awaited()
        self.assertEqual(len(view.children), 3)
        self.assertLess(len(embed), 6000)
        existing.author = Mock(id=7)
        with self.assertRaises(ValueError):
            await self.runtime.publish(self.runtime.incidents.get(self.ident))

    async def test_changed_notice_survives_lost_ack_and_replaces_only_its_own_signal(self):
        import time
        incident = self.runtime.incidents.get(self.ident)
        self.runtime.incidents.delivered(incident, 777, 888)
        incident = self.runtime.incidents.get(self.ident)
        old_snapshot = dict(status='firing', targets=['old-target'], truncated=0)
        key = 'production-notice:'+self.ident
        self.store.put(key, dict(cycle=1, snapshot=old_snapshot, last_sent=time.time()-400))
        channel = Mock(id=777, send=AsyncMock(side_effect=RuntimeError('lost acknowledgement')))
        self.bot.get_channel.return_value = channel
        self.runtime.recover = AsyncMock(return_value=None)
        with self.assertRaises(RuntimeError):await self.runtime.notify(incident)
        pending = self.store.get(key)['pending']
        sent = Mock(id=999)
        self.runtime.recover.return_value = sent
        await self.runtime.notify(incident)
        channel.send.assert_awaited_once()
        self.assertEqual(self.runtime.recover.call_args.args[2], pending['marker'])
        self.assertNotIn('pending', self.store.get(key))
        self.assertEqual(self.store.get(key)['snapshot'], incident_snapshot(incident))
        self.runtime.recover.reset_mock()
        await self.runtime.notify(incident)
        self.runtime.recover.assert_not_awaited()
        self.runtime.incidents.accept('critical', alert('resolved'))
        resolved = self.runtime.incidents.get(self.ident)
        self.runtime.incidents.delivered(resolved, 777, 888)
        previous = Mock(author=self.bot.user, embeds=[types.SimpleNamespace(footer=types.SimpleNamespace(text=pending['marker']))], delete=AsyncMock())
        channel.fetch_message = AsyncMock(return_value=previous)
        self.runtime.recover.return_value = Mock(id=1000)
        await self.runtime.notify(self.runtime.incidents.get(self.ident))
        previous.delete.assert_awaited_once()

    async def test_mixed_group_counts_only_active_targets(self):
        incident = self.runtime.incidents.get(self.ident)
        a = incident['payload']['alerts'][0]
        a['labels']['job_name'] = 'actual-failed-job'
        a['labels']['pod'] = 'metrics-exporter-not-the-target'
        resolved = copy.deepcopy(a);resolved.update(status='resolved');resolved['labels']['job_name']='old-resolved-job'
        incident['payload']['alerts'].append(resolved)
        embed, _ = incident_card(incident)
        self.assertEqual(next(f.value for f in embed.fields if f.name=='Alertes actives'), '1')
        self.assertIn('actual-failed-job', str(embed.to_dict()))
        self.assertNotIn('metrics-exporter-not-the-target', str(embed.to_dict()))


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/"state.db"); self.incidents = Incidents(self.store)
        self.ident = self.incidents.accept("critical", alert())

    def test_repository_context_cannot_write_or_read_sensitive_paths(self):
        self.assertTrue(allowed_path("apps/example/config.yaml"))
        self.assertTrue(readable_path("AGENTS.md"))
        for path in ["AGENTS.md", "apps/example/AGENTS.md", "apps/../.env", "apps/example/secrets.yaml", ".github/workflows/test.yml", "apps/example/charts/chart/a.yaml", "terraform/proxmox/main.tf"]:
            self.assertFalse(allowed_path(path))
        with self.assertRaises(PermissionError):
            Repository().request("POST", "/git/refs", {})

    def test_daily_job_cannot_access_incident_tools(self):
        handlers = {}
        ctx = Mock(current_cron_execution=Mock(return_value=types.SimpleNamespace(job_name="labops-daily:weather")))
        ctx.register_tool.side_effect = lambda **kwargs: handlers.update({kwargs["name"]:kwargs["handler"]})
        register(ctx, dict(channels={"labops-status":dict(cluster=dict(endpoint="https://example.invalid"))}), self.store)
        with patch("labops_daily_test.production_ui.collectors.cluster_status") as observe:
            response = json.loads(handlers["production_incident_context"](dict(incident_id=self.ident, cycle=1)))
        self.assertFalse(response["ok"]); observe.assert_not_called()

    def test_relay_uuid_configuration_updates_both_consumers_and_rollout(self):
        import shutil
        import yaml
        with patch.object(sys, "path", [str(HERE), *sys.path]):
            helper = load_script("hermes_production_configuration", HERE/"configure_production.py")
        target = Path(self.temp.name)/"configuration"; target.mkdir()
        for name in ["production-secrets.yaml", "values.yaml"]:
            shutil.copy(HERE/"clusters/labprod"/name, target/name)
        monitoring = target/"monitoring.yaml"
        shutil.copy(HERE.parents[1]/"platform/observability/labprod/hermes-secret.yaml", monitoring)
        relay = "00000000-0000-4000-8000-000000000001"
        helper.configure(types.SimpleNamespace(relay_token_id=relay), target, monitoring)
        first = (target/"production-secrets.yaml").read_text()
        helper.configure(types.SimpleNamespace(relay_token_id=relay), target, monitoring)
        self.assertEqual((target/"production-secrets.yaml").read_text(), first)
        self.assertEqual(yaml.safe_load(monitoring.read_text())["spec"]["map"][0]["bwSecretId"], relay)
        self.assertEqual(yaml.safe_load((target/"values.yaml").read_text())["podAnnotations"]["labops.bingops.com/relay-credential-revision"], relay)


if __name__ == "__main__":
    unittest.main()
