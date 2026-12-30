"""Offline security and idempotence checks; no GitHub or Discord calls."""

import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError


SPEC = importlib.util.spec_from_file_location("credgraph_ci", Path(__file__).parents[1] / "credgraph-ci.py")
CI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CI)
CANARY = "FAKE_SECRET_VALUE_MUST_NOT_LEAVE_THE_REPORT"
CONTEXT = {"GITHUB_REPOSITORY": "bingops-com/labops", "GITHUB_RUN_ID": "123",
           "GITHUB_REF": "refs/heads/master", "GITHUB_EVENT_NAME": "schedule",
           "GH_TOKEN": "FAKE_AUTH_FOR_OFFLINE_TEST"}


def reports():
    audit = {"findings": [
        {"status": "UNKNOWN", "code": "GRANTS_UNVERIFIED", "credential": "example-identity",
         "message": CANARY, "evidence": [{"source": "bingops-com/labops/.github/workflows/build-push.yml:12", "detail": CANARY, "at": "2026-01-01T00:00:00Z"}]},
        {"status": "MISSING", "code": "SECRET_MISSING", "credential": "example-identity"},
        {"status": "EXPIRED", "code": "CREDENTIAL_EXPIRED", "credential": "example-expired"},
    ], "snapshot": {"complete": False, "unexpected_value": CANARY}}
    plan = {"provider": "github", "rotation": False, "created_at": "2026-01-01T00:00:00Z", "actions": [
        {"operation": "manual", "reason": "create_credential_or_location", "credential": "example-identity",
         "inferred_requirements": [{"target": "bingops-com/labops", "name": "contents", "level": "write"}],
         "consumers": ["bingops-com/labops/.github/workflows/build.yml/job/build/step/1"],
         "locations": ["bingops-com/labops/secret/EXAMPLE_TOKEN"], "steps": [CANARY]},
        {"operation": "manual", "reason": "review_rotation", "credential": "example-expired"},
    ]}
    return audit, plan


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        self.audit, self.plan = reports()
        self.write_reports()
        self.env = patch.dict(os.environ, CONTEXT, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def write_reports(self):
        (self.directory / "audit.json").write_text(json.dumps(self.audit))
        (self.directory / "plan.json").write_text(json.dumps(self.plan))

    def test_only_selected_metadata_survives_and_unknown_is_not_missing(self):
        value = CI.proposal(self.audit, self.plan)
        self.assertNotIn(CANARY, CI.canonical(value) + CI.summary(value))
        self.assertEqual(value["counts"]["UNKNOWN"], 1)
        self.assertEqual(value["counts"]["MISSING"], 1)
        self.assertEqual(value["counts"]["EXPIRED"], 1)
        self.assertEqual(value["execution"], "blocked")
        self.assertTrue(all(action["operation"] == "manual" for action in value["actions"]))

    def test_fingerprint_ignores_timestamps_but_detects_requirement_changes(self):
        first = CI.proposal(self.audit, self.plan)
        self.audit["findings"].reverse()
        self.audit["snapshot"]["captured_at"] = "2030-01-01T00:00:00Z"
        self.plan["created_at"] = "2030-01-01T00:00:00Z"
        self.assertEqual(first, CI.proposal(self.audit, self.plan))
        self.plan["actions"][0]["inferred_requirements"][0]["level"] = "admin"
        self.assertNotEqual(first["fingerprint"], CI.proposal(self.audit, self.plan)["fingerprint"])

    def test_executable_actions_fail_closed(self):
        self.plan["actions"][0]["operation"] = "rotate"
        with self.assertRaises(CI.SafeError):
            CI.proposal(self.audit, self.plan)

    def test_incomplete_json_or_unknown_status_is_not_an_all_clear(self):
        with self.assertRaises(CI.SafeError):
            CI.proposal({}, self.plan)
        with self.assertRaises(CI.SafeError):
            CI.proposal(self.audit, {"provider": "github", "rotation": False})
        self.audit["findings"][0]["status"] = "SECRET_VALUE"
        with self.assertRaises(CI.SafeError):
            CI.proposal(self.audit, self.plan)

    def test_prepare_produces_fixed_outputs_and_numeric_summary(self):
        os.environ["GITHUB_OUTPUT"] = str(self.directory / "outputs")
        os.environ["GITHUB_STEP_SUMMARY"] = str(self.directory / "summary")
        CI.prepare(self.directory)
        self.assertEqual((self.directory / "outputs").read_text(), "needs_attention=true\n")
        self.assertNotIn(CANARY, (self.directory / "summary").read_text())
        self.assertNotIn(CANARY, (self.directory / "proposal.json").read_text())

    def test_untrusted_event_wrong_repo_and_non_default_branch_cannot_publish(self):
        for key, value in (("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_REF", "refs/heads/topic"),
                           ("GITHUB_REPOSITORY", "example/other")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                calls = []
                with self.assertRaises(CI.SafeError):
                    CI.publish(self.directory, api=lambda *a, **k: calls.append(a))
                with self.assertRaises(CI.SafeError):
                    CI.notify(self.directory, send=lambda *a: calls.append(a))
                self.assertEqual(calls, [])

    def test_publish_writes_only_fixed_manual_plan_and_opens_one_pr(self):
        calls = []

        def api(method, path, payload=None, allow_404=False):
            calls.append((method, path, payload))
            if path == "git/ref/heads/master":
                return {"object": {"sha": "a" * 40}}
            if path == "git/ref/heads/" + CI.BRANCH or path.startswith("contents/") and method == "GET":
                return None
            if path.startswith("pulls?"):
                return []
            if path == "pulls":
                return {"html_url": "https://github.com/bingops-com/labops/pull/42"}
            return {}

        CI.publish(self.directory, api=api)
        writes = [c for c in calls if c[0] != "GET"]
        self.assertEqual([(w[0], w[1]) for w in writes], [("POST", "git/refs"), ("PUT", "contents/" + CI.PLAN_PATH), ("POST", "pulls")])
        update = writes[1][2]
        self.assertEqual(update["branch"], CI.BRANCH)
        value = json.loads(base64.b64decode(update["content"]))
        self.assertEqual(value["execution"], "blocked")
        self.assertNotIn(CANARY, json.dumps(writes))

    def test_identical_findings_do_not_commit_or_open_another_pr(self):
        calls = []
        content = base64.b64encode(CI.canonical(CI.proposal(self.audit, self.plan)).encode()).decode()
        os.environ["GITHUB_OUTPUT"] = str(self.directory / "outputs")

        def api(method, path, payload=None, allow_404=False):
            calls.append((method, path))
            if path.startswith("git/ref/"):
                return {"object": {"sha": "a" * 40}}
            if path.startswith("compare/"):
                return {"total_commits": 1, "files": [{"filename": CI.PLAN_PATH}]}
            if path.startswith("contents/"):
                return {"sha": "b" * 40, "content": content}
            if path.startswith("pulls?"):
                return [{"html_url": "https://github.com/bingops-com/labops/pull/42"}]
            self.fail("unexpected API operation")

        CI.publish(self.directory, api=api)
        self.assertTrue(all(method == "GET" for method, _ in calls))
        self.assertIn("changed=false\n", (self.directory / "outputs").read_text())

    def test_unrelated_branch_changes_block_before_any_write(self):
        calls = []

        def api(method, path, payload=None, allow_404=False):
            calls.append((method, path))
            if path.startswith("git/ref/"):
                return {"object": {"sha": "a" * 40}}
            return {"total_commits": 2, "files": [{"filename": ".github/workflows/unrelated.yml"}]}

        with self.assertRaises(CI.SafeError):
            CI.publish(self.directory, api=api)
        self.assertTrue(all(method == "GET" for method, _ in calls))

    def test_discord_sends_counts_and_links_without_values_or_identity_names(self):
        os.environ["CREDGRAPH_DISCORD_WEBHOOK"] = "https://discord.com/api/webhooks/123/FAKE_WEBHOOK_FOR_TESTS"
        os.environ["CREDGRAPH_PR_URL"] = "https://github.com/bingops-com/labops/pull/42"
        calls = []
        CI.notify(self.directory, send=lambda url, payload: calls.append((url, payload)))
        text = json.dumps(calls[0][1])
        for forbidden in (CANARY, "FAKE_WEBHOOK_FOR_TESTS", "example-identity", "EXAMPLE_TOKEN"):
            self.assertNotIn(forbidden, text)
        self.assertIn("UNKNOWN: 1", text)
        self.assertIn("EXPIRED: 1", text)
        self.assertEqual(calls[0][1]["allowed_mentions"], {"parse": []})

    def test_audit_failure_alert_does_not_require_a_report(self):
        os.environ["CREDGRAPH_DISCORD_WEBHOOK"] = "https://discord.com/api/webhooks/123/FAKE_WEBHOOK_FOR_TESTS"
        os.environ["CREDGRAPH_AUDIT_RESULT"] = "failure"
        calls = []
        CI.notify(self.directory / "absent", send=lambda url, payload: calls.append(payload))
        self.assertIn("Audit indisponible", calls[0]["content"])

    def test_missing_webhook_is_optional_and_other_destinations_are_refused(self):
        calls = []
        CI.notify(self.directory, send=lambda *a: calls.append(a))
        self.assertEqual(calls, [])
        os.environ["CREDGRAPH_DISCORD_WEBHOOK"] = "https://example.invalid/FAKE_SECRET"
        with self.assertRaises(CI.SafeError):
            CI.notify(self.directory, send=lambda *a: calls.append(a))
        self.assertEqual(calls, [])

    def test_redirects_and_remote_error_bodies_never_expose_credentials(self):
        self.assertIsNone(CI.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.invalid"))
        remote_error = HTTPError("https://discord.com/" + CANARY, 403, CANARY, {}, io.BytesIO(CANARY.encode()))
        with patch.object(CI.request.OpenerDirector, "open", side_effect=remote_error):
            with self.assertRaises(CI.SafeError) as caught:
                CI.http_json("https://discord.com/api/webhooks/123/FAKE", "POST", {})
        self.assertNotIn(CANARY, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
