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
from labops_daily_test.production_ui import ProductionRuntime, incident_card, register
from labops_daily_test.repository import Repository, allowed_path, readable_path, create_draft_pr, propose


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
        self.config = dict(discord=dict(owner_id="111111111111111", guild_id="222222222222222"), production=dict(channels=dict(critical="777")))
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

    async def test_agent_is_a_single_native_owner_requested_readonly_job(self):
        incident = self.runtime.incidents.get(self.ident)
        self.runtime.incidents.delivered(incident, 777, 888)
        thread = Mock(id=333, archived=False, send=AsyncMock())
        channel = Mock(threads=[], create_thread=AsyncMock(return_value=thread))
        self.bot.get_channel.side_effect = lambda ident: {777:channel, 333:thread}.get(ident)
        self.runtime.recover = AsyncMock(return_value=None)
        jobs = Mock(list_jobs=Mock(return_value=[]), create_job=Mock(return_value=dict(id="native-job")))
        with patch.dict("sys.modules", {"cron":types.SimpleNamespace(jobs=jobs)}):
            await self.runtime.start_agent(self.runtime.incidents.get(self.ident))
            await self.runtime.start_agent(self.runtime.incidents.get(self.ident))
        jobs.create_job.assert_called_once()
        kwargs = jobs.create_job.call_args.kwargs
        self.assertEqual(kwargs["enabled_toolsets"], ["production_agent"])
        self.assertEqual(kwargs["deliver"], "discord:333")
        self.assertEqual(kwargs["repeat"], 1)
        self.assertEqual(self.store.get("incident-thread:333"), dict(incident_id=self.ident, cycle=1))

    async def test_bot_reuses_only_its_own_incident_message(self):
        incident = self.runtime.incidents.get(self.ident)
        embed, view = incident_card(incident)
        existing = Mock(id=888, author=self.bot.user, embeds=[embed], edit=AsyncMock())
        self.runtime.incidents.delivered(incident, 777, 888)
        channel = Mock(id=777, fetch_message=AsyncMock(return_value=existing), send=AsyncMock())
        self.bot.get_channel.return_value = channel
        await self.runtime.publish(self.runtime.incidents.get(self.ident))
        existing.edit.assert_awaited_once(); channel.send.assert_not_awaited()
        self.assertEqual(len(view.children), 2)
        self.assertLess(len(embed), 6000)
        existing.author = Mock(id=7)
        with self.assertRaises(ValueError):
            await self.runtime.publish(self.runtime.incidents.get(self.ident))


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/"state.db"); self.incidents = Incidents(self.store)
        self.ident = self.incidents.accept("critical", alert())
        self.before = "kind: ConfigMap\ndata:\n  setting: before\n"
        self.after = "kind: ConfigMap\ndata:\n  setting: after\n"
        self.repository = Mock(base=Mock(return_value=dict(sha="a"*40)), read=Mock(return_value=dict(content=self.before, sha256=hashlib.sha256(self.before.encode()).hexdigest())))
        self.params = dict(incident_id=self.ident, cycle=1, base_sha="a"*40, title="Correct the observed setting", summary="Evidence and limitations for owner review.",
                           edits=[dict(path="apps/example/config.yaml", expected_sha256=hashlib.sha256(self.before.encode()).hexdigest(), content=self.after)])

    def test_paths_stale_bases_credentials_and_plaintext_secrets_are_rejected(self):
        self.assertTrue(allowed_path("apps/example/config.yaml"))
        self.assertTrue(readable_path("AGENTS.md"))
        self.assertTrue(readable_path("apps/example/AGENTS.md"))
        for path in ["AGENTS.md", "apps/example/AGENTS.md", "apps/../.env", "apps/example/secrets.yaml", ".github/workflows/test.yml", "apps/example/charts/chart/a.yaml", "terraform/proxmox/main.tf"]:
            self.assertFalse(allowed_path(path))
        bad = copy.deepcopy(self.params); bad["edits"][0]["expected_sha256"] = "stale"
        with self.assertRaises(ValueError): propose(self.incidents, self.repository, bad)
        bad = copy.deepcopy(self.params); bad["edits"][0]["content"] = "kind: Secret\nstringData:\n  value: FAKE_TEST_ONLY\n"
        with self.assertRaises(ValueError): propose(self.incidents, self.repository, bad)

    def test_model_proposal_is_durable_and_cannot_create_a_pr(self):
        first = propose(self.incidents, self.repository, self.params)
        self.assertEqual(first, propose(self.incidents, self.repository, self.params))
        self.repository.request.assert_not_called()
        proposal = self.incidents.proposal(first["proposal_id"])
        self.assertIn("-  setting: before", proposal["payload"]["diff"])
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(PermissionError):
            create_draft_pr(self.repository, proposal)
        self.repository.request.assert_not_called()

    def test_github_pr_is_draft_atomic_and_retries_reuse_existing_pr(self):
        ident = propose(self.incidents, self.repository, self.params)["proposal_id"]
        proposal = self.incidents.proposal(ident)
        repo = Mock(base=Mock(return_value=dict(commit=dict(tree=dict(sha="base-tree")))))
        repo.request.side_effect = [[], None, dict(sha="blob"), dict(sha="tree"), dict(sha="commit"), dict(ref="branch"), dict(html_url="https://github.com/bingops-com/labops/pull/999")]
        with patch.dict(os.environ, dict(LABOPS_GITHUB_TOKEN="TEST_ONLY_NEVER_A_REAL_TOKEN")):
            url = create_draft_pr(repo, proposal)
        self.assertEqual(url, "https://github.com/bingops-com/labops/pull/999")
        calls = repo.request.call_args_list
        self.assertTrue(calls[-1].args[2]["draft"])
        self.assertTrue(all("merge" not in call.args[1] for call in calls))
        self.assertEqual(calls[-3].args[2]["parents"], ["a"*40])
        repo.request.reset_mock(); repo.request.side_effect = [[dict(html_url=url)]]
        with patch.dict(os.environ, dict(LABOPS_GITHUB_TOKEN="TEST_ONLY_NEVER_A_REAL_TOKEN")):
            self.assertEqual(create_draft_pr(repo, proposal), url)
        self.assertEqual(repo.request.call_count, 1)

    def test_daily_job_cannot_access_incident_tools(self):
        handlers = {}
        ctx = Mock(current_cron_execution=Mock(return_value=types.SimpleNamespace(job_name="labops-daily:weather")))
        ctx.register_tool.side_effect = lambda **kwargs: handlers.update({kwargs["name"]:kwargs["handler"]})
        register(ctx, {}, self.store)
        with patch("labops_daily_test.production_ui.collectors.cluster_status") as observe:
            response = json.loads(handlers["production_incident_context"](dict(incident_id=self.ident, cycle=1)))
        self.assertFalse(response["ok"]); observe.assert_not_called()

    def test_uuid_configuration_preserves_mappings_and_rolls_secret_consumers(self):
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
        github = "00000000-0000-4000-8000-000000000002"
        helper.configure(types.SimpleNamespace(relay_token_id=relay, github_token_id=github), target, monitoring)
        first = (target/"production-secrets.yaml").read_text()
        helper.configure(types.SimpleNamespace(relay_token_id=relay, github_token_id=None), target, monitoring)
        self.assertEqual((target/"production-secrets.yaml").read_text(), first)
        self.assertEqual(yaml.safe_load(monitoring.read_text())["spec"]["map"][0]["bwSecretId"], relay)
        annotations = yaml.safe_load((target/"values.yaml").read_text())["podAnnotations"]
        self.assertEqual(annotations["labops.bingops.com/github-credential-revision"], github)


if __name__ == "__main__":
    unittest.main()
