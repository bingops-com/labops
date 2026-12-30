"""Offline behavior/contract tests; no account, Discord or cluster access."""
import asyncio
import importlib.util
import json
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import subprocess
import time
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from contextlib import closing
from zoneinfo import ZoneInfo

import yaml
from croniter import croniter

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("labops_daily_test", HERE / "extension/__init__.py", submodule_search_locations=[str(HERE / "extension")])
extension = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = extension
spec.loader.exec_module(extension)
from labops_daily_test.core import Store, canonical_url, channel_name, load_config, reconcile_jobs, publication_hint
from labops_daily_test import collectors
from labops_daily_test.discord_ui import Runtime, attach, embed_for, view_for


def load_script(name, filename):
    script_spec = importlib.util.spec_from_file_location(name, filename)
    module = importlib.util.module_from_spec(script_spec)
    script_spec.loader.exec_module(module)
    return module


class StateTests(unittest.TestCase):
    def test_publication_feedback_explains_owned_validation_without_leaking_other_errors(self):
        self.assertIn('une seule fois', publication_hint(ValueError('unknown or duplicate source_id')))
        self.assertIn('180', publication_hint(ValueError('invalid item text lengths')))
        self.assertNotIn('PRIVATE_TEST_VALUE', publication_hint(ValueError('upstream credential=PRIVATE_TEST_VALUE')))
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = Store(Path(self.temporary.name) / "state.sqlite3")

    def proposal(self, channel="news", title="Kubernetes update"):
        sources = self.store.sources(channel, [dict(url="https://kubernetes.io/blog/update?utm_source=x", title=title, tags=["Kubernetes"])])
        item = dict(source_id=sources[0]["source_id"], title=title, summary="Résumé vérifiable", why="Pertinent pour le lab")
        return self.store.enqueue(channel, "Ton briefing", [item])

    def test_source_canonicalization_and_forged_source_rejection(self):
        self.assertEqual(canonical_url("https://example.com/a/?utm_medium=x&b=2#x"), "https://example.com/a?b=2")
        with self.assertRaises(ValueError):
            canonical_url("https://token@localhost/")
        with self.assertRaises(ValueError):
            self.store.enqueue("news", "x", [dict(source_id="invented")])
        ident = self.proposal()
        self.assertEqual(self.store.briefing(ident)["payload"]["items"][0]["url"], "https://kubernetes.io/blog/update")

    def test_same_proposal_is_idempotent_and_outage_coalesces(self):
        first = self.proposal()
        self.assertEqual(first, self.proposal())
        second = self.proposal(title="New title")
        self.assertEqual([row["id"] for row in self.store.pending()], [second])
        self.store.delivered(second, 123, 456)
        self.assertEqual(self.store.pending(), [])
        self.assertEqual(self.store.board("news")["message_id"], "456")

    def test_cross_channel_sources_cannot_be_published(self):
        ident = self.proposal()
        item = self.store.briefing(ident)["payload"]["items"][0]
        with self.assertRaises(ValueError):
            self.store.enqueue("other", "x", [item])

    def test_published_news_cannot_reappear_but_state_can_refresh(self):
        ident = self.proposal()
        self.store.delivered(ident, 123, 456)
        item = self.store.briefing(ident)["payload"]["items"][0]
        with self.assertRaises(ValueError):
            self.store.enqueue("news", "again", [item])
        self.store.enqueue("news", "state refresh", [item], repeat_sources=True)

    def test_preferences_deduplicate_interactions_and_persist(self):
        ident = self.proposal()
        self.assertTrue(self.store.interact("a", "owner", "more", ident))
        self.assertFalse(self.store.interact("a", "owner", "more", ident))
        reopened = Store(self.store.path)
        self.assertEqual(reopened.preferences("owner", "news"), [dict(topic="Kubernetes", score=1)])
        reopened.interact("b", "owner", "less", ident)
        self.assertEqual(reopened.preferences("owner", "news")[0]["score"], 0)

    def test_archive_pruning_preserves_favourites_and_current_board(self):
        saved = self.proposal()
        self.store.interact("save", "owner", "save", saved, 0)
        self.store.interact("dismiss", "owner", "dismiss", saved, 0)
        self.assertTrue(self.store.get("dismissed-source:owner:"+self.store.briefing(saved)["payload"]["items"][0]["source_id"]))
        old = self.proposal(title="old unsaved")
        latest = self.proposal(title="current")
        self.store.delivered(latest, 123, 456)
        with self.store.db() as db:
            db.execute("UPDATE briefings SET created=0")
        self.store.prune(1)
        self.assertEqual(self.store.saved("owner")[0]["briefing_id"], saved)
        self.assertEqual(self.store.briefing(latest)["id"], latest)
        with self.assertRaises(ValueError):
            self.store.briefing(old)

    def test_training_is_recorded_separately_and_survives_restart(self):
        self.store.record_training(dict(exercise="Service", minutes=18, assistance="doc officielle", mistakes="mauvais label", next_review="2026-12-05"))
        self.assertEqual(Store(self.store.path).training()[0]["payload"]["minutes"], 18)
        with self.assertRaises(ValueError):
            self.store.record_training(dict(minutes=-1))


class ScheduleTests(unittest.TestCase):
    def test_unicode_display_names_keep_stable_channel_keys(self):
        channel = dict(discord_name="🌤️┃météo-antibes")
        self.assertEqual(channel_name("weather", channel), "🌤️┃météo-antibes")
        self.assertEqual(channel_name("weather", {}), "weather")
        for invalid in ("", "x"*101, "name\nsecond-line"):
            with self.assertRaises(ValueError):
                channel_name("weather", dict(discord_name=invalid))

    def test_retained_briefings_in_agreed_window_and_dst(self):
        config = load_config(HERE / "clusters/labprod/briefings.yaml")
        self.assertEqual(set(config["channels"]), {"trends", "tech-discovery", "labops-status", "software-updates"})
        for date in ("2026-03-29T00:00:00", "2026-10-25T00:00:00"):
            base = datetime.fromisoformat(date).replace(tzinfo=ZoneInfo("Europe/Paris"))
            for channel in config["channels"].values():
                fire = croniter(channel["schedule"], base).get_next(datetime)
                self.assertEqual(fire.hour, 7)
                self.assertTrue(30 <= fire.minute <= 59)
                self.assertEqual(fire.date(), base.date())

    def test_reconciliation_preserves_schedule_slot_and_unrelated_jobs(self):
        config = dict(timezone="Europe/Paris", channels={"weather": dict(schedule="30 7 * * *", instructions="météo")})
        api = Mock()
        api.list_jobs.return_value = []
        reconcile_jobs(config, api)
        desired = api.create_job.call_args.kwargs
        self.assertFalse(desired["catch_up"])
        self.assertEqual(desired["deliver"], "local")
        api.list_jobs.return_value = [dict(desired, id="ours", enabled=True, schedule=dict(kind="cron", expr="30 7 * * *")), dict(name="other", id="other", enabled=True)]
        reconcile_jobs(config, api)
        api.update_job.assert_not_called()
        api.pause_job.assert_not_called()
        reconcile_jobs(dict(config, channels={}), api)
        api.pause_job.assert_called_once_with("ours", reason="removed from Git")


class CollectorTests(unittest.TestCase):
    def test_large_cluster_preserves_argo_events_and_exact_counts(self):
        pods = [dict(name=f"pod-{i}", namespace="test", phase="Running", ready=True, restarts=0) for i in range(2000)]
        pods.append(dict(name="failed-job", namespace="test", phase="Failed", restarts=2))
        apps = [dict(name="app", health="Degraded", sync="OutOfSync")]
        events = [dict(reason="FailedScheduling", last_observed="2026-12-02T10:00:00Z")]
        observation = json.loads(json.dumps(collectors.compact_observation(dict(pods=pods, applications=apps, events=events))))
        self.assertEqual(observation["pods"]["total"], 2001)
        self.assertEqual(observation["pods"]["phases"]["Running"], 2000)
        self.assertEqual(observation["applications"]["attention"], apps)
        self.assertEqual(observation["events"]["recent"], events)
        self.assertLess(len(json.dumps(observation)), 4000)

    @patch.object(collectors, "fetch")
    def test_rss_dates_atom_and_tracking(self, fetch):
        fetch.return_value = b'<rss><channel><item><title>A &amp; B</title><link>https://example.com/news</link><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate><description>&lt;b&gt;source&lt;/b&gt;</description></item></channel></rss>'
        rows = collectors.feed(dict(name="primary", url="https://example.com/rss"), now=datetime.fromisoformat("2026-12-01T12:00:00+00:00").timestamp())
        self.assertEqual(rows[0]["title"], "A & B")
        fetch.return_value = b'<!DOCTYPE x [<!ENTITY x "test">]><rss/>'
        with self.assertRaises(ValueError):
            collectors.feed(dict(name="bad", url="https://example.com/rss"))

    @patch.object(collectors, "fetch")
    def test_weather_current_and_hourly_snapshot_cross_midnight_without_guessing(self, fetch):
        fetch.return_value=dict(current=dict(time="2026-12-02T22:15",temperature_2m=10.6,is_day=0),hourly=dict(time=["2026-12-02T22:00","2026-12-02T23:00","2026-12-03T00:00","2026-12-03T01:00","2026-12-03T02:00","2026-12-03T03:00"],temperature_2m=[11,10,9,8,7,6],weather_code=[0]*6,is_day=[0]*6),daily=dict(time=["2026-12-02","2026-12-03"],temperature_2m_max=[15,14]))
        result=collectors.weather(dict(latitude=43.5804,longitude=7.1251))
        today,tomorrow=[json.loads(row["excerpt"]) for row in result]
        self.assertEqual([x["temperature_2m"] for x in today["hourly"]],[10,9,8,7])
        self.assertNotIn("current",tomorrow);self.assertEqual(today["current"]["temperature_2m"],10.6)
        self.assertLessEqual(len(result[0]["url"]),512)
        self.assertIn("collected_at",today)

    @patch.object(collectors, "fetch")
    def test_failed_source_is_explicit_not_a_fake_healthy_result(self, fetch):
        fetch.side_effect = TimeoutError("sensitive upstream message")
        rows, errors = collectors.collect(dict(feeds=[dict(name="feed", url="https://example.com/feed")]))
        self.assertEqual(rows, [])
        self.assertEqual(errors, [dict(source="feed", error="TimeoutError")])

    @patch.object(collectors, "fetch")
    def test_jobs_exclude_expired_overseas_and_commercial(self, fetch):
        base = dict(title="DevOps Engineer", address=dict(isOverseas=False), description="Kubernetes", metadata=dict(jobDetailsUrl="https://www.mycareersfuture.gov.sg/job/test", expiryDate="2999-01-01"))
        fetch.return_value = dict(results=[base, dict(base, title="Sales"), dict(base, address=dict(isOverseas=True)), dict(base, metadata=dict(expiryDate="2000-01-01"))])
        self.assertEqual(len(collectors.jobs(dict(queries=["devops"]))), 1)

    @patch.object(collectors, "fetch")
    def test_jobs_require_explicit_sponsorship_without_local_only_or_negative_terms(self, fetch):
        base = dict(title="DevOps Engineer", address=dict(isOverseas=False), metadata=dict(jobDetailsUrl="https://example.com/job", expiryDate="2999-01-01"))
        descriptions = ["Kubernetes. Visa sponsorship is available.", "Relocation support and Kubernetes.",
                        "No visa sponsorship. Visa sponsorship is available.", "We do not provide visa sponsorship.",
                        "Singaporeans and PRs only. Visa sponsorship is available.",
                        "Must have an existing work pass. Visa sponsorship is available."]
        fetch.return_value = dict(results=[dict(base, description=description) for description in descriptions])
        rows = collectors.jobs(dict(queries=["devops"], require_explicit_sponsorship=True))
        self.assertEqual(len(rows), 1)
        details = json.loads(rows[0]["excerpt"])
        self.assertIn("Visa sponsorship is available", details["sponsorship_evidence"])
        self.assertIn("confirmer", details["work_pass"])


class DiscordTests(unittest.IsolatedAsyncioTestCase):
    async def test_old_default_signature_remains_owned_after_a_display_name_change(self):
        import discord
        old=discord.Embed();old.set_footer(text='03 déc. · 12:00 Paris / Hubertnetes · saas ideas')
        message=Mock(author=types.SimpleNamespace(id=123),embeds=[old])
        self.assertTrue(self.runtime.owned(message,'saas-ideas'))
        self.assertFalse(self.runtime.owned(message,'weather'))
        message.author.id=999
        self.assertFalse(self.runtime.owned(message,'saas-ideas'))

    async def test_native_handler_attachment_bootstraps_an_already_connected_bot(self):
        bot = Mock()
        bot.is_ready.return_value = True
        with patch.object(Runtime, "on_ready", new_callable=AsyncMock) as ready:
            attach(bot, {}, None)
            await asyncio.sleep(0)
            ready.assert_awaited_once()
            self.assertEqual(bot.add_listener.call_count, 3)
            ready.reset_mock()
            bot.is_ready.return_value = False
            attach(bot, {}, None)
            await asyncio.sleep(0)
            ready.assert_not_awaited()

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name) / "state.db")
        source = self.store.sources("weather", [dict(url="https://example.com/news", tags=["météo"])])[0]
        self.ident = self.store.enqueue("weather", "Résumé", [dict(source_id=source["source_id"], title="Antibes", summary="Prévisions", why="Sortir")])
        self.briefing = self.store.briefing(self.ident)
        self.config = dict(discord=dict(guild_id="111111111111111", owner_id="222222222222222"), channels=dict(weather=dict(title="Météo")))
        self.bot = Mock(user=types.SimpleNamespace(id=123))
        self.runtime = Runtime(self.bot, self.config, self.store)

    async def test_native_discord_component_and_embed_limits(self):
        view = view_for(self.briefing)
        self.assertEqual(len(view.children), 5)  # One selector and four board actions.
        details = view_for(self.briefing, 0)
        self.assertEqual(len(details.children), 7)
        self.assertEqual({c.custom_id.split(":")[2] for c in details.children}, {"details", "save", "dismiss", "more", "less", "refresh", "ask"})
        self.assertTrue(all(len(c.custom_id) <= 100 for c in view.children))
        self.assertLessEqual(len(embed_for(self.briefing, self.config["channels"]["weather"])), 6000)
        self.assertEqual(len(view.to_components()), 2)

    async def test_weather_metrics_use_collected_numbers_not_model_text(self):
        source = self.store.sources("weather", [dict(url="https://example.com/weather", excerpt=json.dumps(dict(time="2026-12-02", temperature_2m_min=6.8, temperature_2m_max=14.6, precipitation_probability_max=0, wind_speed_10m_max=11, weather_code=0)))])[0]
        ident = self.store.enqueue("weather", "A misleading model claim", [dict(source_id=source["source_id"], title="Forecast", summary="999 degrees", why="Take a jacket")])
        card = embed_for(self.store.briefing(ident), dict(title="Weather", layout="weather"), store=self.store)
        self.assertIn("15°", card.description)
        self.assertNotIn("Antibes · 15°", card.title) # Daily maximum is never a current temperature.
        self.assertNotIn("999", str(card.to_dict()))
        self.assertTrue(all(len(f.value) <= 1024 for f in card.fields))

    async def test_weather_compact_card_sorts_days_and_keeps_snapshot_time(self):
        days=[]
        for date, code in [("2026-12-03",61),("2026-12-02",0),("2026-12-04",3),("2026-12-05",95)]:
            facts=dict(time=date,weather_code=code,temperature_2m_min=7.1,temperature_2m_max=14.6,precipitation_probability_max=20,wind_speed_10m_max=19,collected_at="2026-12-02T20:00:00+00:00")
            if date=="2026-12-02":
                facts.update(current=dict(temperature_2m=10.6,apparent_temperature=9.7,weather_code=0,is_day=0,wind_speed_10m=8),hourly=[dict(time="2026-12-02T22:00",temperature_2m=9.2,weather_code=3,is_day=0)])
            days.append(dict(url="https://example.com/weather/"+date,excerpt=json.dumps(facts)))
        sources=self.store.sources("weather",days)
        items=[dict(source_id=x["source_id"],title="Long model title",summary="Do not print this weather essay",why="Unwanted paragraph") for x in sources]
        ident=self.store.enqueue("weather","Unwanted summary",items)
        card=embed_for(self.store.briefing(ident),dict(title="Weather",layout="weather"),store=self.store)
        self.assertEqual(card.title,"Antibes · 11°")
        self.assertIn("🌙",card.description);self.assertIn("Ressenti 10°",card.description)
        self.assertEqual(len(card.fields),2);self.assertEqual(card.fields[0].name,"Prochaines heures")
        self.assertIn("🌧️",card.fields[1].value);self.assertIn("⛈️",card.fields[1].value)
        self.assertIn("02/12 21:00 Paris",card.footer.text)
        self.assertTrue(self.runtime.owned(Mock(author=self.bot.user,embeds=[card]),"weather"))
        self.assertNotIn("Unwanted",str(card.to_dict()));self.assertNotIn("essay",str(card.to_dict()))
        self.assertLess(len(card),450)

    async def test_presentation_refresh_retains_message_and_dismissal(self):
        self.store.put("channels", dict(weather=777))
        self.store.delivered(self.ident, 777, 888)
        self.config["discord"]["owner_id"] = "222222222222222"
        self.runtime.publish = AsyncMock()
        await self.runtime.refresh_boards()
        self.runtime.publish.assert_awaited_once()
        self.assertEqual(self.store.board("weather")["message_id"], "888")
        self.runtime.publish.reset_mock()
        self.store.put(f"dismissed:222222222222222:{self.ident}:-1", True)
        await self.runtime.refresh_boards()
        self.runtime.publish.assert_not_awaited()

    async def test_provisioned_display_name_preserves_identity_and_manual_renames(self):
        class Category:
            id = 42
            text_channels = []
            edit = AsyncMock()
        class TextChannel:
            id = 777
            category_id = 42
            edit = AsyncMock()
        category, target = Category(), TextChannel()
        target.name = "custom-name"
        owner = object()
        guild = types.SimpleNamespace(default_role=object(), me=object(), categories=[category],
                                      get_member=Mock(return_value=owner),
                                      get_channel=Mock(side_effect=lambda ident: category if ident == 42 else target),
                                      create_text_channel=AsyncMock(return_value=target))
        self.bot.get_guild.return_value = guild
        self.config["discord"]["category"] = "📰 DAILY BRIEFING"
        self.config["channels"]["weather"]["discord_name"] = "🌤️┃météo-antibes"
        self.store.put("category_id", 42)
        with patch("labops_daily_test.discord_ui.discord.CategoryChannel", Category), patch("labops_daily_test.discord_ui.discord.TextChannel", TextChannel):
            await self.runtime.ensure_channels()
            self.assertEqual(guild.create_text_channel.call_args.args[0], "🌤️┃météo-antibes")
            self.assertEqual(self.store.get("channels"), dict(weather=777))
            guild.create_text_channel.reset_mock()
            target.edit.reset_mock()
            del self.config["channels"]["weather"]["discord_name"]
            await self.runtime.ensure_channels()
            guild.create_text_channel.assert_not_awaited()
            self.assertNotIn("name", target.edit.call_args.kwargs)
            self.config["channels"]["weather"]["discord_name"] = "☀️・antibes"
            await self.runtime.ensure_channels()
            self.assertEqual(target.edit.call_args.kwargs["name"], "☀️・antibes")
            self.assertEqual(self.store.get("channels"), dict(weather=777))

    async def test_restart_edits_existing_board_instead_of_posting(self):
        self.store.put("channels", dict(weather=777))
        self.store.delivered(self.ident, 777, 888)
        existing = Mock(id=888, author=self.bot.user, embeds=[embed_for(self.briefing, self.config["channels"]["weather"])], edit=AsyncMock())
        channel = Mock(id=777, fetch_message=AsyncMock(return_value=existing), send=AsyncMock())
        self.bot.get_channel.return_value = channel
        await self.runtime.publish(self.briefing)
        existing.edit.assert_awaited_once()
        channel.send.assert_not_awaited()

    async def test_category_migration_keeps_channels_messages_and_favourites(self):
        class Category:
            def __init__(self, ident):
                self.id, self.text_channels = ident, []
                self.edit = AsyncMock()
        class TextChannel:
            id, category_id = 777, 42
            edit = AsyncMock()
        personal, labops, target = Category(42), Category(43), TextChannel()
        lookup = {42: personal, 43: labops, 777: target}
        guild = types.SimpleNamespace(default_role=object(), me=object(), categories=[personal, labops],
                                      get_member=Mock(return_value=object()), get_channel=lookup.get,
                                      create_text_channel=AsyncMock(), create_category=AsyncMock())
        self.bot.get_guild.return_value = guild
        self.config["discord"].update(category="Personal", categories=dict(labops="LabOps"))
        self.config["channels"]["weather"]["category"] = "labops"
        self.store.put("category_id", 42)  # Legacy default-category state.
        self.store.put("categories", dict(labops=43))
        self.store.put("channels", dict(weather=777))
        self.store.delivered(self.ident, 777, 888)
        self.store.interact("owner-save", self.config["discord"]["owner_id"], "save", self.ident, 0)
        with patch("labops_daily_test.discord_ui.discord.CategoryChannel", Category), patch("labops_daily_test.discord_ui.discord.TextChannel", TextChannel):
            await self.runtime.ensure_channels()
            self.assertIs(target.edit.call_args.kwargs["category"], labops)
            self.assertEqual(self.store.board("weather")["message_id"], "888")
            self.assertEqual(len(self.store.saved(self.config["discord"]["owner_id"])), 1)
            self.assertEqual(self.store.get("categories"), dict(default=42, labops=43))
            guild.create_text_channel.assert_not_awaited()
            guild.create_category.assert_not_awaited()
            target.category_id = 43
            target.edit.reset_mock()
            await self.runtime.ensure_channels()
            self.assertNotIn("category", target.edit.call_args.kwargs)
            target.category_id = 999
            target.edit.reset_mock()
            with self.assertRaises(ValueError):
                await self.runtime.ensure_channels()
            target.edit.assert_not_awaited()

    async def test_other_users_denied_before_state_or_model_work(self):
        interaction = Mock(data=dict(custom_id=f"ldb:a:save:{self.ident}:-1"), user=Mock(id=9), guild_id=111111111111111,
                           response=Mock(send_message=AsyncMock(), defer=AsyncMock()))
        await self.runtime.on_interaction(interaction)
        interaction.response.send_message.assert_awaited_once()
        interaction.response.defer.assert_not_awaited()
        self.assertEqual(self.store.saved("9"), [])

    async def test_buttons_work_on_new_runtime_without_registered_view_state(self):
        interaction = Mock(id=5, data=dict(custom_id=f"ldb:a:save:{self.ident}:0"), user=Mock(id=222222222222222), guild_id=111111111111111,
                           response=Mock(defer=AsyncMock()), followup=Mock(send=AsyncMock()))
        await Runtime(self.bot, self.config, Store(self.store.path)).on_interaction(interaction)
        self.assertEqual(self.store.saved("222222222222222")[0]["item"], 0)


class BackupAndConfigurationTests(unittest.TestCase):
    def test_discord_intent_setup_is_scoped_and_idempotent(self):
        setup = load_script("hermes_discord_setup", HERE/"discord_setup.py")
        request = Mock(side_effect=[dict(id="123", flags=64), dict(id="123", flags=64 | (1 << 19))])
        state = setup.reconcile_application(request, "123", apply=True)
        self.assertTrue(state["message_content_intent_enabled"])
        self.assertEqual(request.call_args.args, ("PATCH", {"flags": 64 | (1 << 19)}))
        request = Mock(return_value=dict(id="123", flags=(1 << 19)))
        self.assertFalse(setup.reconcile_application(request, "123", apply=True)["changed"])
        self.assertEqual(request.call_count, 1)
        with self.assertRaises(ValueError):
            setup.reconcile_application(request, "wrong-bot", apply=True)

    def test_oauth_resend_targets_only_configured_owner_and_never_returns_code(self):
        setup = load_script("hermes_discord_resend", HERE/"discord_setup.py")
        request = Mock(side_effect=[dict(id="private-channel"), dict(id="notice")])
        result = setup.resend_login(request, "user_code=TEST_ONLY_NOT_A_REAL_CODE verify=https://auth.openai.com/codex/device", "configured-owner")
        self.assertEqual(request.call_args_list[0].args, ("POST", {"recipient_id": "configured-owner"}, "/users/@me/channels"))
        self.assertEqual(request.call_args_list[1].args[2], "/channels/private-channel/messages")
        self.assertNotIn("TEST_ONLY_NOT_A_REAL_CODE", json.dumps(result))
        request.reset_mock()
        self.assertFalse(setup.resend_login(request, "wrote OpenAI Codex credentials", "configured-owner")["sent"])
        request.assert_not_called()
        with self.assertRaises(ValueError):
            setup.resend_login(request, "login timed out", "configured-owner")

    def test_restore_refuses_existing_data_and_archive_traversal(self):
        import io
        restore = load_script("hermes_restore", HERE/"backup/restore.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target, scratch = root/"target", root/"scratch"
            target.mkdir()
            scratch.mkdir()
            archive = root/"bad.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                entry = tarfile.TarInfo("home/../../escaped")
                entry.size = 1
                tar.addfile(entry, io.BytesIO(b"x"))
            with self.assertRaises(ValueError):
                restore.restore(archive, target, scratch)
            (target/"existing").write_text("preserve")
            with self.assertRaises(ValueError):
                restore.restore(archive, target, scratch)
            self.assertEqual((target/"existing").read_text(), "preserve")

    def test_online_sqlite_snapshot_includes_uncheckpointed_wal_and_no_symlinks(self):
        snapshot = load_script("hermes_snapshot", HERE / "backup/snapshot.py")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home, output = root/"home", root/"output"
            home.mkdir()
            (home/"config.yaml").write_text("model: test\n")
            (home/"auth.json").write_text('{"fixture":"NOT_A_REAL_TOKEN"}')
            (home/"escape").symlink_to("/etc/passwd")
            db = sqlite3.connect(home/"state.db")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE fixture(value)")
            db.execute("INSERT INTO fixture VALUES(42)")
            db.commit()
            # Native Hermes also has idle WAL databases with no -wal/-shm.
            # Opening those for a read-only SQL backup still creates sidecars.
            with closing(sqlite3.connect(home/"idle.db")) as idle:
                idle.execute("PRAGMA journal_mode=WAL")
                idle.execute("CREATE TABLE fixture(value)")
                idle.execute("INSERT INTO fixture VALUES(43)")
                idle.commit()
            self.assertFalse((home/"idle.db-shm").exists())
            snapshot.snapshot(home, output)
            db.close()
            with tarfile.open(output/"hermes.tar.gz") as archive:
                self.assertNotIn("home/escape", archive.getnames())
            restore = load_script("hermes_restore_roundtrip", HERE/"backup/restore.py")
            destination = root/"restored"
            destination.mkdir()
            original_copystat = shutil.copystat

            def pvc_copystat(source, target, **kwargs):
                if Path(target) == destination:
                    raise PermissionError("fsGroup cannot change metadata of the PVC mount root")
                return original_copystat(source, target, **kwargs)

            with patch.object(shutil, "copystat", side_effect=pvc_copystat):
                restore.restore(output/"hermes.tar.gz", destination, output)
            with closing(sqlite3.connect(destination/"state.db")) as restored:
                self.assertEqual(restored.execute("SELECT value FROM fixture").fetchone()[0], 42)
            with closing(sqlite3.connect(destination/"idle.db")) as restored:
                self.assertEqual(restored.execute("SELECT value FROM fixture").fetchone()[0], 43)

    @unittest.skipUnless(shutil.which("rclone"), "rclone unavailable")
    def test_backup_encryption_upload_and_readback_without_network(self):
        import os
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            staging = root/"staging"
            staging.mkdir()
            (staging/"hermes.tar.gz").write_bytes(b"TEST_ONLY_PRIVATE_ARCHIVE_CONTENT")
            (staging/"stamp").write_text(datetime.now(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H-%M-%SZ"))
            env = dict(os.environ, RCLONE_CONFIG="/dev/null", HERMES_BACKUP_STAGING=str(staging),
                       HERMES_BACKUP_PASSWORD="TEST_ONLY_NEVER_A_REAL_PASSWORD", RCLONE_CONFIG_ENCRYPTED_TYPE="crypt",
                       RCLONE_CONFIG_ENCRYPTED_REMOTE=str(root/"ciphertext"), RCLONE_CONFIG_ENCRYPTED_FILENAME_ENCRYPTION="standard")
            result = subprocess.run(["sh", str(HERE/"backup/upload.sh")], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            files = [p for p in (root/"ciphertext").rglob("*") if p.is_file()]
            self.assertEqual(len(files), 1)
            self.assertNotIn(b"TEST_ONLY_PRIVATE_ARCHIVE_CONTENT", files[0].read_bytes())
            self.assertNotIn("TEST_ONLY_NEVER_A_REAL_PASSWORD", result.stdout+result.stderr)

    def test_configure_is_local_idempotent_and_requires_model_before_activation(self):
        configure = load_script("hermes_configure", HERE / "configure.py")
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)
            for name in ("briefings.yaml", "values.yaml", "backup.yaml", "kustomization.yaml", "secrets.yaml.example"):
                shutil.copy(HERE/"clusters/labprod"/name, target/name)
            initial_values = yaml.safe_load((target/"values.yaml").read_text())
            initial_values["replicaCount"] = 0
            initial_values["config"]["model"]["default"] = None
            (target/"values.yaml").write_text(yaml.safe_dump(initial_values))
            initial_backup = yaml.safe_load((target/"backup.yaml").read_text())
            initial_backup["spec"]["suspend"] = True
            (target/"backup.yaml").write_text(yaml.safe_dump(initial_backup))
            args = types.SimpleNamespace(guild_id="111111111111111", owner_id="222222222222222", discord_token_id="00000000-0000-4000-8000-000000000001", backup_password_id="00000000-0000-4000-8000-000000000002", model=None, activate=False)
            configure.configure(args, target)
            first = (target/"secrets.yaml").read_text()
            configure.configure(args, target)
            self.assertEqual(first, (target/"secrets.yaml").read_text())
            self.assertEqual(yaml.safe_load((target/"values.yaml").read_text())["replicaCount"], 0)
            args.activate = True
            with self.assertRaises(ValueError):
                configure.configure(args, target)
            args.model = "TEST_MODEL_NOT_AN_ENTITLEMENT"
            configure.configure(args, target)
            self.assertEqual(yaml.safe_load((target/"values.yaml").read_text())["replicaCount"], 1)
            self.assertFalse(yaml.safe_load((target/"backup.yaml").read_text())["spec"]["suspend"])


if __name__ == "__main__":
    unittest.main()
