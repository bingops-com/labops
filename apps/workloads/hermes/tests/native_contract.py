"""Load the real extension and cron APIs from an explicitly supplied Hermes source.

Run with HERMES_SOURCE_DIR pointing to the pinned v0.23.5 source checkout.
Only temporary local state is created; no provider, bot or cluster connection.
"""
import os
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
        assert len(manager._platform_handler_factories["discord"]) == 2
        assert len(manager._plugin_tool_names) == 7
        assert "labops.daily-briefing" in manager._system_prompt_sections
        from cron import jobs
        core = sys.modules[loaded.module.__name__ + ".core"]
        config = core.load_config(ROOT/"clusters/labprod/briefings.yaml")
        core.reconcile_jobs(config, jobs)
        first = jobs.list_jobs(include_disabled=True)
        assert len(first) == 8
        slots = {job["id"]: job["next_run_at"] for job in first}
        core.reconcile_jobs(config, jobs)
        assert slots == {job["id"]: job["next_run_at"] for job in jobs.list_jobs(include_disabled=True)}
        assert all(job["timezone"] == "Europe/Paris" for job in first)
        assert all(job["deliver"] == "local" for job in first)
        manager.unload()
        print("PASS: native plugin registration and 8 idempotent Europe/Paris cron jobs.")


if __name__ == "__main__":
    main()
