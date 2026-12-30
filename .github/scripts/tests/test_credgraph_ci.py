"""Offline regression tests: report-only defaults and aggregate-only publication."""

import ast
import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

SCRIPT = Path(__file__).parents[1] / "credgraph-ci.py"
WORKFLOW = SCRIPT.parents[1] / "workflows/credgraph.yml"
SPEC = importlib.util.spec_from_file_location("credgraph_ci", SCRIPT)
CI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CI)
CANARY = "FAKE_PRIVATE_CREDENTIAL_INVENTORY_DO_NOT_PUBLISH"
CONTEXT = {"GITHUB_REPOSITORY": "bingops-com/labops", "GITHUB_RUN_ID": "123",
           "GITHUB_REF": "refs/heads/master", "GITHUB_EVENT_NAME": "schedule",
           "GH_TOKEN": "FAKE_GITHUB_AUTH_FOR_TESTS",
           "CREDGRAPH_DISCORD_WEBHOOK": "https://discord.com/api/webhooks/123/FAKE_WEBHOOK_FOR_TESTS"}


def audit_fixture(statuses=("UNKNOWN", "MISSING", "EXPIRED"), complete=False):
    return {"findings": [{"status": s, "code": CANARY, "credential": CANARY,
                          "message": CANARY, "evidence": [{"source": CANARY, "detail": CANARY}]}
                         for s in statuses],
            "snapshot": {"complete": complete, "secrets": [CANARY], "credentials": [CANARY],
                         "grants": [{"target": CANARY, "name": CANARY, "level": "admin"}]},
            "graph": {"dependencies": [CANARY]}}


def job_condition(name):
    # Standard-library-only parsing of this workflow's folded job if expression.
    block = WORKFLOW.read_text().split("\n  " + name + ":\n", 1)[1]
    lines = block.splitlines()
    start = lines.index("    if: >-") + 1
    condition = []
    for line in lines[start:]:
        if not line.startswith("      "):
            break
        condition.append(line.strip())
    return " ".join(condition)


def condition_result(expression, **context):
    values = {"github.event_name": "schedule", "github.ref": "refs/heads/master",
              "inputs.publish_pr": False, "inputs.notify_discord": False,
              "needs.audit.outputs.has_confirmed_findings": "true",
              "needs.audit.outputs.has_review_candidates": "false",
              "needs.audit.result": "success"}
    values.update(context)
    for key in sorted(values, key=len, reverse=True):
        expression = expression.replace(key, repr(values[key]))
    expression = expression.replace("always()", "True").replace(" == true", " == True")
    expression = expression.replace("&&", "and").replace("||", "or")

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            values = [evaluate(n) for n in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq):
            return evaluate(node.left) == evaluate(node.comparators[0])
        raise AssertionError("Unexpected workflow expression syntax")
    return evaluate(ast.parse(expression, mode="eval"))


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.public = self.root / "public"
        self.audit = audit_fixture()
        self.write_audit()
        self.env = patch.dict(os.environ, CONTEXT, clear=True)
        self.env.start()
        self.stdout = patch("sys.stdout", new_callable=io.StringIO)
        self.stdout.start()

    def tearDown(self):
        self.stdout.stop()
        self.env.stop()
        self.tmp.cleanup()

    def write_audit(self):
        path = self.private / "audit.json"
        path.write_text(json.dumps(self.audit))
        path.chmod(0o600)

    def prepare(self):
        CI.prepare(self.private, self.public)
        return CI.load_public(self.public)

    def opt_in(self, operation):
        os.environ["GITHUB_EVENT_NAME"] = "workflow_dispatch"
        os.environ[{"publish": "CREDGRAPH_PUBLISH_PR", "notify": "CREDGRAPH_NOTIFY_DISCORD"}[operation]] = "true"

    def test_every_event_and_ref_defaults_to_report_only_before_reading_any_file(self):
        for event in ("push", "schedule", "pull_request", "pull_request_target", "workflow_dispatch"):
            for ref in ("refs/heads/master", "refs/heads/topic", "refs/pull/42/merge"):
                with self.subTest(event=event, ref=ref), patch.dict(os.environ, {"GITHUB_EVENT_NAME": event, "GITHUB_REF": ref}):
                    calls = []
                    with patch.object(CI, "load_json", side_effect=AssertionError("default attempted report read")):
                        CI.publish(self.root / "absent", api=lambda *a, **k: calls.append(a))
                        CI.notify(self.root / "absent", send=lambda *a: calls.append(a))
                    self.assertEqual(calls, [])

    def test_opt_in_is_independent_and_requires_trusted_manual_master_event(self):
        self.opt_in("publish")
        self.assertTrue(CI.opted_in("publish"))
        self.assertFalse(CI.opted_in("notify"))
        for key, value in (("GITHUB_EVENT_NAME", "push"), ("GITHUB_EVENT_NAME", "schedule"),
                           ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_REF", "refs/heads/topic"),
                           ("GITHUB_REPOSITORY", "example/other"), ("CREDGRAPH_PUBLISH_PR", "1")):
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                self.assertFalse(CI.opted_in("publish"))
        with patch.dict(os.environ, {"CREDGRAPH_PUBLISH_PR": "false", "CREDGRAPH_NOTIFY_DISCORD": "true"}):
            self.assertFalse(CI.opted_in("publish"))
            self.assertTrue(CI.opted_in("notify"))

    def test_actual_workflow_job_guards_default_off_and_use_separate_opt_ins(self):
        for job, flag in (("propose", "inputs.publish_pr"), ("notify", "inputs.notify_discord")):
            expression = job_condition(job)
            for event in ("push", "schedule", "pull_request", "pull_request_target", "workflow_dispatch"):
                for ref in ("refs/heads/master", "refs/heads/topic"):
                    with self.subTest(job=job, event=event, ref=ref):
                        context = {"github.event_name": event, "github.ref": ref}
                        self.assertFalse(condition_result(expression, **context))
                        context[flag] = True
                        self.assertEqual(condition_result(expression, **context), event == "workflow_dispatch" and ref == "refs/heads/master")
        self.assertFalse(condition_result(job_condition("propose"), **{
            "github.event_name": "workflow_dispatch", "inputs.publish_pr": True,
            "needs.audit.outputs.has_confirmed_findings": "false",
            "needs.audit.outputs.has_review_candidates": "false"}))
        text = WORKFLOW.read_text()
        for name in ("publish_pr", "notify_discord"):
            match = re.search(r"^      " + name + r":\n((?:        [^\n]*\n)+)", text, re.MULTILINE)
            self.assertIsNotNone(match)
            self.assertIn("type: boolean", match.group(1))
            self.assertIn("default: false", match.group(1))

    def test_actual_workflow_uploads_only_exact_aggregate_file_and_always_cleans_details(self):
        text = WORKFLOW.read_text()
        self.assertEqual(text.count("uses: actions/upload-artifact@"), 1)
        upload = text.split("uses: actions/upload-artifact@", 1)[1].split("\n  propose:", 1)[0]
        self.assertIn("path: ${{ runner.temp }}/credgraph-public/aggregate.json", upload)
        self.assertNotIn("*", upload)
        self.assertNotIn("credgraph-private", upload)
        self.assertIn('umask 077', text)
        cleanup = text.split("- name: Delete private details even after failure", 1)[1].split("- name: Upload", 1)[0]
        self.assertIn("if: always()", cleanup)
        self.assertIn(" cleanup ", cleanup)

    def test_private_details_never_enter_public_files_outputs_or_summary(self):
        os.environ["GITHUB_OUTPUT"] = str(self.root / "outputs")
        os.environ["GITHUB_STEP_SUMMARY"] = str(self.root / "summary")
        value = self.prepare()
        self.assertEqual([p.name for p in self.public.iterdir()], ["aggregate.json"])
        text = (self.public / "aggregate.json").read_text() + (self.root / "outputs").read_text() + (self.root / "summary").read_text()
        self.assertNotIn(CANARY, text)
        self.assertNotIn("grants", text)
        self.assertNotIn("credential", CI.canonical(value))
        self.assertNotIn("findings\": [", text)
        self.assertEqual(value["confirmed_findings"], 2)
        self.assertEqual(value["coverage"]["unknown_findings"], 1)
        self.assertIn("has_unknown_coverage=true", text)

    def test_unknown_only_is_coverage_not_a_confirmed_issue_or_pr_trigger(self):
        self.audit = audit_fixture(("UNKNOWN",), complete=False)
        self.write_audit()
        value = self.prepare()
        self.assertEqual(value["confirmed_findings"], 0)
        self.assertEqual(value["review_candidates"], 0)
        self.assertTrue(CI.unknown_coverage(value))
        self.opt_in("publish")
        calls = []
        CI.publish(self.public, api=lambda *a, **k: calls.append(a))
        self.assertEqual(calls, [])
        self.assertIn("not a confirmed issue or an all-clear", CI.summary(value))

    def test_heuristic_broad_access_and_unused_are_review_candidates_not_confirmed(self):
        value = CI.aggregate(audit_fixture(("OVERPRIVILEGED", "UNUSED_CANDIDATE"), complete=True))
        self.assertEqual(value["confirmed_findings"], 0)
        self.assertEqual(value["review_candidates"], 2)

    def test_complete_metadata_collection_does_not_make_unknown_identity_healthy(self):
        value = CI.aggregate(audit_fixture(("UNKNOWN",), complete=True))
        self.assertTrue(value["coverage"]["inventory_complete"])
        self.assertTrue(CI.unknown_coverage(value))
        self.assertFalse(CI.actionable(value))
        self.assertEqual(value["confirmed_findings"], 0)

    def test_private_changes_with_same_counts_do_not_change_public_fingerprint(self):
        first = CI.aggregate(self.audit)
        self.audit["findings"].reverse()
        self.audit["snapshot"]["grants"] = [{"target": "FAKE_OTHER_PRIVATE_TARGET"}]
        self.audit["findings"][0]["credential"] = "FAKE_OTHER_PRIVATE_ID"
        self.assertEqual(first, CI.aggregate(self.audit))

    def test_unprotected_reports_and_overlapping_or_symlink_destinations_are_refused(self):
        (self.private / "audit.json").chmod(0o644)
        with self.assertRaises(CI.SafeError):
            CI.prepare(self.private, self.public)
        self.write_audit()
        for destination in (self.private, self.private / "public", self.root):
            with self.assertRaises(CI.SafeError):
                CI.prepare(self.private, destination)
        link = self.root / "link"
        link.symlink_to(self.private, target_is_directory=True)
        with self.assertRaises(CI.SafeError):
            CI.prepare(self.private, link)

    def test_cleanup_removes_private_files_without_publishing_them(self):
        for name in CI.PRIVATE_FILES:
            (self.private / name).write_text(CANARY)
        CI.cleanup(self.private)
        self.assertFalse(self.private.exists())
        self.assertFalse(self.public.exists())

    def test_malformed_input_or_unknown_status_never_becomes_an_all_clear(self):
        for audit in ({}, {"findings": [], "snapshot": {}}, audit_fixture(("INVALID",))):
            with self.assertRaises(CI.SafeError):
                CI.aggregate(audit)

    def test_public_loader_rejects_any_extra_detail_even_with_valid_counts(self):
        value = self.prepare()
        for key, detail in (("findings", [CANARY]), ("grants", [CANARY]), ("inventory", CANARY)):
            bad = dict(value)
            bad[key] = detail
            (self.public / "aggregate.json").write_text(json.dumps(bad))
            self.opt_in("publish")
            with self.assertRaises(CI.SafeError):
                CI.publish(self.public, api=lambda *a, **k: self.fail("extra details reached API"))
            self.opt_in("notify")
            with self.assertRaises(CI.SafeError):
                CI.notify(self.public, send=lambda *a: self.fail("extra details reached Discord"))

    def test_explicit_pr_opt_in_writes_only_aggregate_counts_to_fixed_path(self):
        self.prepare()
        self.opt_in("publish")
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
        CI.publish(self.public, api=api)
        writes = [c for c in calls if c[0] != "GET"]
        self.assertEqual([(w[0], w[1]) for w in writes], [("POST", "git/refs"), ("PUT", "contents/" + CI.REPORT_PATH), ("POST", "pulls")])
        written = json.loads(base64.b64decode(writes[1][2]["content"]))
        self.assertEqual(written, CI.load_public(self.public))
        self.assertTrue(writes[2][2]["draft"])
        self.assertNotIn(CANARY, json.dumps(writes))
        self.assertFalse(CI.opted_in("notify"))

    def test_unchanged_aggregate_counts_are_idempotent_and_unrelated_branches_block(self):
        value = self.prepare()
        self.opt_in("publish")
        content = base64.b64encode(CI.canonical(value).encode()).decode()
        calls = []
        def api(method, path, payload=None, allow_404=False):
            calls.append((method, path))
            if path.startswith("git/ref/"):
                return {"object": {"sha": "a" * 40}}
            if path.startswith("compare/"):
                return {"total_commits": 1, "files": [{"filename": CI.REPORT_PATH}]}
            if path.startswith("contents/"):
                return {"sha": "b" * 40, "content": content}
            if path.startswith("pulls?"):
                return [{"html_url": "https://github.com/bingops-com/labops/pull/42"}]
            self.fail("unexpected API operation")
        CI.publish(self.public, api=api)
        self.assertTrue(all(method == "GET" for method, _ in calls))
        def unrelated(method, path, payload=None, allow_404=False):
            self.assertEqual(method, "GET")
            if path.startswith("git/ref/"):
                return {"object": {"sha": "a" * 40}}
            return {"total_commits": 1, "files": [{"filename": ".github/workflows/unrelated.yml"}]}
        with self.assertRaises(CI.SafeError):
            CI.publish(self.public, api=unrelated)

    def test_explicit_discord_opt_in_sends_separate_unknown_counts_only(self):
        self.prepare()
        self.opt_in("notify")
        calls = []
        CI.notify(self.public, send=lambda url, payload: calls.append(payload))
        text = json.dumps(calls)
        self.assertNotIn(CANARY, text)
        self.assertNotIn("FAKE_WEBHOOK_FOR_TESTS", text)
        self.assertIn("Confirmed findings: 2", text)
        self.assertIn("UNKNOWN coverage findings: 1", text)
        self.assertEqual(calls[0]["allowed_mentions"], {"parse": []})
        self.assertFalse(CI.opted_in("publish"))

    def test_audit_failure_notification_requires_opt_in_and_never_establishes_issues(self):
        os.environ["CREDGRAPH_AUDIT_RESULT"] = "failure"
        calls = []
        CI.notify(self.root / "absent", send=lambda *a: calls.append(a))
        self.assertEqual(calls, [])
        self.opt_in("notify")
        CI.notify(self.root / "absent", send=lambda url, payload: calls.append(payload))
        self.assertIn("confirmed findings not established", calls[0]["content"])

    def test_webhook_destinations_redirects_and_error_bodies_fail_closed(self):
        self.prepare()
        self.opt_in("notify")
        with patch.dict(os.environ, {"CREDGRAPH_DISCORD_WEBHOOK": "https://example.invalid/FAKE_SECRET"}):
            with self.assertRaises(CI.SafeError):
                CI.notify(self.public, send=lambda *a: self.fail("wrong destination"))
        self.assertIsNone(CI.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.invalid"))
        remote_error = HTTPError("https://discord.com/" + CANARY, 403, CANARY, {}, io.BytesIO(CANARY.encode()))
        with patch.object(CI.request.OpenerDirector, "open", side_effect=remote_error):
            with self.assertRaises(CI.SafeError) as caught:
                CI.http_json("https://discord.com/api/webhooks/123/FAKE", "POST", {})
        self.assertNotIn(CANARY, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
