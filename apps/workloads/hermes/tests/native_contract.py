"""Load the real extension and cron APIs from an explicitly supplied Hermes source.

Run with HERMES_SOURCE_DIR pointing to the pinned v0.23.5 source checkout.
Only temporary local state is created; no provider, bot or cluster connection.
"""
import asyncio
import os
from unittest.mock import AsyncMock, Mock, patch
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = Path(os.environ["HERMES_SOURCE_DIR"]).resolve()
    sys.path.insert(0, str(source))
    with tempfile.TemporaryDirectory() as temporary:
        home = Path(temporary)
        os.environ["HERMES_HOME"] = str(home)
        os.environ["BRIEFING_CONFIG"] = str(ROOT / "clusters/labprod/briefings.yaml")
        (home/"config.yaml").write_text("plugins:\n  enabled: [labops-daily-briefing]\n")
        target = home/"plugins/labops-daily-briefing"
        shutil.copytree(ROOT/"extension", target, ignore=shutil.ignore_patterns("__pycache__"))
        from hermes_cli.plugins import PluginManager
        from hermes_cli.plugins_manifest import parse_manifest_file
        manifest = parse_manifest_file(target/"plugin.yaml", target, "user", "")
        manager = PluginManager(scope_key=str(home), owner_home=home)
        manager._load_plugin(manifest)
        loaded = manager._plugins[manifest.name]
        assert loaded.enabled and not loaded.error, loaded.error
        assert len(manager._platform_handler_factories["discord"]) == 5
        assert len(manager._plugin_tool_names) == 15
        assert "labops.daily-briefing" in manager._system_prompt_sections
        # Hermes deduplicates by plugin and qualname, not module/function identity.
        factories=manager.get_platform_handler_factories("discord")
        assert len({(plugin,factory.__qualname__) for factory,plugin in factories})==5
        from gateway.platforms.base import BasePlatformAdapter
        from types import SimpleNamespace
        adapter=SimpleNamespace(platform=SimpleNamespace(value="discord"),name="Discord",_plugin_handler_native=None,_plugin_handlers_wired=None)
        bot=Mock(user=Mock(id=42),is_ready=Mock(return_value=False))
        with patch("hermes_cli.plugins.get_plugin_manager",return_value=manager):
            BasePlatformAdapter._wire_plugin_handlers(adapter,bot)
            BasePlatformAdapter._wire_plugin_handlers(adapter,bot)
        assert len(adapter._plugin_handlers_wired)==5 and bot.add_listener.call_count==12

        from cron import jobs
        core = sys.modules[loaded.module.__name__ + ".core"]
        config = core.load_config(ROOT/"clusters/labprod/briefings.yaml")
        core.reconcile_jobs(config, jobs)
        music = sys.modules[loaded.module.__name__ + ".spotify_music"]
        music.reconcile(config, jobs)
        inbox = sys.modules[loaded.module.__name__ + ".inbox"]
        inbox.reconcile(config, jobs)
        retired = jobs.list_jobs(include_disabled=True)
        assert len(retired) == len(config["channels"])+1
        assert not any(j['name'] in {music.JOB, inbox.TICK} for j in retired)
        # Exercise disabled feature entry points with temporary jobs, not production settings.
        import copy
        fixture = copy.deepcopy(config)
        fixture['music_briefing']['enabled'] = True
        fixture['personal_inbox']['enabled'] = True
        music.reconcile(fixture, jobs)
        inbox.reconcile(fixture, jobs)
        first = jobs.list_jobs(include_disabled=True)
        assert len(first) == len(config["channels"])+3
        musical = next(j for j in first if j["name"]==music.JOB)
        assert musical["no_agent"] is True and musical["script"]==music.SCRIPT
        assert musical["enabled_toolsets"]==[]
        radar=sys.modules[loaded.module.__name__+'.trend_radar']
        sampling=next(j for j in first if j['name']==radar.JOB)
        assert sampling['no_agent'] is True and sampling['script']==radar.SCRIPT and sampling['enabled_toolsets']==[]
        slots = {job["id"]: job["next_run_at"] for job in first}
        core.reconcile_jobs(config, jobs)
        music.reconcile(config, jobs)
        inbox.reconcile(config, jobs)
        assert slots == {job["id"]: job["next_run_at"] for job in jobs.list_jobs(include_disabled=True)}
        assert all(job["timezone"] == "Europe/Paris" for job in first)
        assert all(job["deliver"] == "local" for job in first)
        # Exercise the actual no_agent runner, not only its registration. The
        # disabled fixture proves entry-point execution without API/model calls.
        import json
        from cron.scheduler import _run_no_agent_job
        disabled=json.loads(json.dumps(config));disabled['music_briefing']['enabled']=False;disabled['personal_inbox']['enabled']=False
        disabled['channels']['trends']['radar_sampling']=False
        disabled_path=home/'music-disabled.json';disabled_path.write_text(json.dumps(disabled))
        script_directory=home/'scripts/labops-music'
        shutil.copytree(ROOT/'extension',script_directory,ignore=shutil.ignore_patterns('__pycache__'))
        runnable=dict(musical,script=str(script_directory/'spotify_music.py'),interpreter=sys.executable)
        with patch.dict(os.environ,{'BRIEFING_CONFIG':str(disabled_path)}):
            ok,_,output,error=_run_no_agent_job(runnable,musical['id'],music.JOB,None)
        assert ok and error is None and json.loads(output)['disabled'] is True, error or output
        inbox_job=next(j for j in first if j['name']==inbox.TICK)
        with patch.dict(os.environ,{'BRIEFING_CONFIG':str(disabled_path)}):
            ok,_,output,error=_run_no_agent_job(dict(inbox_job,script=str(script_directory/'inbox.py'),interpreter=sys.executable),inbox_job['id'],inbox.TICK,None)
        assert ok and json.loads(output)['disabled'] is True, error or output
        with patch.dict(os.environ,{'BRIEFING_CONFIG':str(disabled_path)}):
            ok,_,output,error=_run_no_agent_job(dict(sampling,script=str(script_directory/'trend_radar.py'),interpreter=sys.executable),sampling['id'],radar.JOB,None)
        assert ok and json.loads(output)['disabled'] is True,error or output
        # Exercise the actual owner callback with real native job validation.
        # Only Discord transport is mocked, and all state lives in this temporary home.
        from types import SimpleNamespace
        production = sys.modules[loaded.module.__name__ + ".production_ui"]
        async def owner_callback():
            store = core.Store(home/"acceptance.sqlite3")
            thread = Mock(id=333, archived=False, send=AsyncMock())
            channel = Mock(threads=[], create_thread=AsyncMock(return_value=thread))
            bot = Mock(user=Mock(id=42), get_channel=Mock(side_effect=lambda ident: {777:channel,333:thread}.get(ident)))
            runtime = production.ProductionRuntime(bot, config, store)
            runtime.recover = AsyncMock(return_value=None)
            ident = runtime.incidents.accept("infrastructure", dict(status="firing",groupLabels=dict(alertname="OfflineNativeContract",namespace="gatus"),alerts=[dict(status="firing",labels={})]))
            runtime.incidents.delivered(runtime.incidents.get(ident),777,888)
            click = SimpleNamespace(id="offline-contract-click",data=dict(custom_id=f"lpi:repair:{ident}:1"),user=SimpleNamespace(id=int(config["discord"]["owner_id"])),guild_id=int(config["discord"]["guild_id"]),response=SimpleNamespace(defer=AsyncMock()),followup=SimpleNamespace(send=AsyncMock()))
            await runtime.on_interaction(click)
            incident = runtime.incidents.get(ident)
            assert incident["job_id"], "real native scheduler rejected the owner callback"
            created = next(job for job in jobs.list_jobs(True) if job["id"]==incident["job_id"])
            assert created["schedule"]["kind"]=="once" and created["repeat"]["times"]==1
            assert created["deliver"]=="discord:333" and created["enabled_toolsets"]==["production_agent"]
            assert "grace_minutes" not in created
            assert created["wrap_response"] is False
            assert store.get("incident-thread:333")["grant_id"]=="offline-contract-click"
            await runtime.on_interaction(click)
            assert len(jobs.list_jobs(True))==len(first)+1, "repeat callback created a second repair job"
        async def software_owner_callback():
            import json,time
            software=sys.modules[loaded.module.__name__+".software_updates"]
            store=core.Store(home/"software-acceptance.sqlite3")
            thread=Mock(id=333,send=AsyncMock(return_value=Mock(id=444)))
            channel=Mock(threads=[],create_thread=AsyncMock(return_value=thread))
            bot=Mock(user=Mock(id=42),get_channel=Mock(return_value=channel))
            runtime=software.Runtime(bot,config,store)
            item=dict(component="cert-manager",before="v1.20.0",after="v1.21.3",application="cert-manager-labprod")
            ident="0123456789abcdef"
            source=store.sources("software-updates",[dict(url="https://example.com/release")])[0]
            briefing=store.enqueue("software-updates","Test",[dict(source_id=source["source_id"],title="Release",summary="Test",why="")])
            store.delivered(briefing,777,888)
            with store.db() as db:
                db.execute("INSERT INTO software_updates VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(ident,str(config['discord']['owner_id']),'a'*40,json.dumps([item]),json.dumps([item]),'choosing',time.time(),time.time()+3600,None,None,None,None,None,None))
            click=SimpleNamespace(data=dict(custom_id="lsu:start:"+ident),user=SimpleNamespace(id=int(config['discord']['owner_id'])),guild_id=int(config['discord']['guild_id']),response=SimpleNamespace(defer=AsyncMock()),followup=SimpleNamespace(send=AsyncMock()))
            with patch(software.__name__+".available",return_value=True):await runtime.on_interaction(click)
            request=runtime.updates.get(ident)
            assert request['job_id'], 'real scheduler rejected update launch'
            created=next(j for j in jobs.list_jobs(True) if j['id']==request['job_id'])
            assert created['schedule']['kind']=='once' and created['enabled_toolsets']==['software_updates']
            assert created['wrap_response'] is False and 'grace_minutes' not in created
            assert store.get('software-thread:333')==ident
        asyncio.run(owner_callback())
        asyncio.run(software_owner_callback())
        personal=inbox.Inbox(home/'inbox-native-fixture.sqlite3')
        personal.capture('123456789','TEST_ONLY_NATIVE_CAPTURE')
        inbox.queue(personal,jobs)
        first_message_job=personal.message('123456789')['job']
        inbox.queue(personal,jobs)
        assert personal.message('123456789')['job']==first_message_job
        created=next(j for j in jobs.list_jobs(True) if j['id']==first_message_job)
        assert created['schedule']['kind']=='once' and created['repeat']['times']==1
        assert created['enabled_toolsets']==['personal_inbox'] and created['deliver']=='local'
        manager.unload()
        print("PASS: native plugin registration and idempotent Europe/Paris cron jobs (music/reminders without a model) and owner callback through native one-shot scheduling.")


if __name__ == "__main__":
    main()
