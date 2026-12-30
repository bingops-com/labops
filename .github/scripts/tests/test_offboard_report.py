"""Boundary and policy tests: no model, cloud account or cluster required."""
import importlib.util
import json
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("offboard_report", ROOT / ".github/scripts/offboard-report.py")
REPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPORT)


class OffboardReportTests(unittest.TestCase):
    def test_projection_removes_payloads_but_preserves_references(self):
        marker = "SYNTHETIC_NEVER_EXPOSE_VALUE"
        doc = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "consumer", "namespace": "demo", "annotations": {"opaque": marker}}, "spec": {"template": {"metadata": {"labels": {"app": "consumer"}}, "spec": {"containers": [{"name": "app", "image": marker, "command": [marker], "env": [{"name": "PASSWORD", "value": marker}, {"name": "DB", "valueFrom": {"secretKeyRef": {"name": "login", "key": "password"}}}]}], "volumes": [{"persistentVolumeClaim": {"claimName": "retained"}}]}}}}
        projected = REPORT.manifest(doc)
        text = json.dumps(projected)
        self.assertNotIn(marker, text)
        self.assertIn('"name": "login"', text)
        self.assertIn('"claimName": "retained"', text)
        self.assertIn("[redacted]", text)
        self.assertEqual(projected["metadata"]["name"], "consumer")

    def test_secret_and_configmap_values_do_not_reach_snapshot(self):
        marker = "SYNTHETIC_NEVER_EXPOSE_VALUE"
        for kind in ("Secret", "SealedSecret", "ConfigMap"):
            with self.subTest(kind=kind):
                document = {"apiVersion": "v1", "kind": kind, "metadata": {"name": "retained"}, "data": {"key": marker}, "stringData": {"key": marker}, "spec": {"encryptedData": {"key": marker}}}
                self.assertNotIn(marker, json.dumps(REPORT.manifest(document)))

    def test_sensitive_inputs_are_rejected_without_opening(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("secret.yaml", "terraform.tfstate", "kubeconfig.yaml", ".env"):
                (root / name).write_text("SYNTHETIC_PRIVATE_INPUT")
                with self.assertRaises(REPORT.BoundaryError):
                    REPORT.approved(root, name)

    def test_traversal_and_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "real.yaml").write_text("kind: Service\n")
            (root / "link.yaml").symlink_to(root / "real.yaml")
            for path in ("../real.yaml", "/etc/passwd", "link.yaml", "bad\nname.yaml"):
                with self.subTest(path=path), self.assertRaises(REPORT.BoundaryError):
                    REPORT.approved(root, path)

    def test_duplicate_keys_aliases_and_unsafe_tags_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.yaml"
            for text in ("kind: Service\nkind: Secret\n", "a: &a {key: value}\nb: *a\n", "!!python/object/apply:os.system ['echo unsafe']\n"):
                path.write_text(text)
                with self.assertRaises(REPORT.BoundaryError):
                    list(REPORT.documents(path))

    def test_archive_tampering_stops_before_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / ".github/offboard"
            package.mkdir(parents=True)
            for name in ("source.json", "source.tar.gz"):
                shutil.copyfile(ROOT / ".github/offboard" / name, package / name)
            with (package / "source.tar.gz").open("ab") as file:
                file.write(b"tampering")
            with patch.object(REPORT.subprocess, "run") as process, self.assertRaises(REPORT.BoundaryError):
                REPORT.build_tool(root, root)
            process.assert_not_called()

    def test_candidate_cannot_be_promoted_by_projection(self):
        report = {"resources": [{"status": "REMOVE CANDIDATE", "sources": [{"path": "manifest.yaml", "line": 1}], "evidence": []}, {"status": "KEEP", "sources": [{"path": ".offboard.yaml", "line": 7}], "evidence": []}], "edges": [{"source": {"path": "manifest.yaml", "line": 4}}]}
        REPORT.source_citations(report, {"manifest.yaml": {1: 5, 4: 20}})
        self.assertEqual(report["resources"][0]["status"], "REVIEW")
        self.assertEqual(report["resources"][1]["status"], "KEEP")
        self.assertEqual(report["resources"][0]["sources"][0]["line"], 5)
        self.assertEqual(report["resources"][1]["sources"][0]["path"], ".github/offboard/inventory.yaml")
        self.assertEqual(report["edges"][0]["source"]["line"], 20)

    def test_renderer_overrides_remain_visible(self):
        app = {"kind": "Application", "metadata": {"name": "example"}, "spec": {"source": {"path": "apps/example", "kustomize": {"images": ["SYNTHETIC_NEVER_EXPOSE_VALUE"]}}, "sources": [{"helm": {"values": "SYNTHETIC_NEVER_EXPOSE_VALUE"}}]}}
        projected = REPORT.manifest(app)
        self.assertIn("kustomize", projected["spec"]["source"])
        self.assertIn("sources", projected["spec"])
        self.assertNotIn("SYNTHETIC_NEVER_EXPOSE_VALUE", json.dumps(projected))

    def test_embedded_repository_credentials_are_rejected(self):
        app = {"kind": "Application", "spec": {"source": {"repoURL": "https://user:private@example.invalid/repo"}}}
        with self.assertRaises(REPORT.BoundaryError):
            REPORT.manifest(app)

    def test_atomic_output_does_not_follow_file_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root / "unrelated"
            original.write_text("ORIGINAL")
            output = root / "reports"
            output.mkdir()
            (output / "report.json").symlink_to(original)
            REPORT.write_report(output, "report.json", "SAFE_REPORT")
            self.assertEqual(original.read_text(), "ORIGINAL")
            self.assertFalse((output / "report.json").is_symlink())

    def test_runtime_environment_has_no_credentials_or_agent(self):
        resources = [{"kind": kind, "group": group, "name": name, "namespace": "games", "sources": [], "evidence": [], "status": "KEEP"} for kind, group, name in [("Cluster", "postgresql.cnpg.io", "arcade-postgresql"), ("ScheduledBackup", "postgresql.cnpg.io", "arcade-postgresql-daily"), ("ObjectStore", "barmancloud.cnpg.io", "arcade-postgresql")]]
        reply = SimpleNamespace(returncode=0, stdout=json.dumps({"resources": resources, "edges": []}).encode())
        scope = {"applications": ["games-labprod"], "limitations": ["Projected input requires review"]}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(REPORT.os.environ, {"GH_TOKEN": "SYNTHETIC_TOKEN", "OFFBOARD_AGENT_TOKEN": "SYNTHETIC_MODEL_TOKEN", "KUBECONFIG": "unapproved-config", "TF_VAR_password": "SYNTHETIC_PASSWORD"}), patch.object(REPORT, "snapshot", return_value=(scope, {}, [])), patch.object(REPORT, "build_tool", return_value=(Path(tmp) / "tool", {"revision": "a" * 40, "version": "test"})), patch.object(REPORT.subprocess, "run", return_value=reply) as process:
            output = Path(tmp) / "reports"
            REPORT.run(ROOT, output, "games-labprod")
            self.assertEqual([call.args[0][1] for call in process.call_args_list], ["analyze", "plan"])
            for call in process.call_args_list:
                self.assertEqual(set(call.kwargs["env"]), {"PATH", "HOME", "LANG"})
                self.assertNotIn("--agent", call.args[0])
                self.assertNotIn("--publish", call.args[0])
            for path in output.iterdir():
                self.assertNotIn("SYNTHETIC_", path.read_text())

    def test_kustomize_credentials_are_not_copied(self):
        doc = {"kind": "Kustomization", "resources": ["https://user:private@example.invalid/repo"]}
        with self.assertRaises(REPORT.BoundaryError):
            REPORT.manifest(doc)

    def test_scope_cannot_expand_into_terraform_or_operator_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            config = repo / ".github/offboard"
            config.mkdir(parents=True)
            (config / "scope.json").write_text(json.dumps({"applications": ["app"], "files": ["terraform/state.yaml"], "directories": []}))
            (config / "inventory.yaml").write_text("version: 1\napplications: {app: {paths: [apps/app], namespace: demo}}\n")
            output = repo / "projection"
            output.mkdir()
            with self.assertRaises(REPORT.BoundaryError):
                REPORT.snapshot(repo, output)

    def test_unknown_status_fails_closed(self):
        report = {"resources": [{"status": "SAFE_TO_DROP", "sources": [], "evidence": []}], "edges": []}
        with self.assertRaises(REPORT.BoundaryError):
            REPORT.source_citations(report, {})

    def test_workflow_remains_manual_read_only_and_pinned(self):
        workflow_path = ROOT / ".github/workflows/offboard-readonly.yml"
        text = workflow_path.read_text()
        workflow = REPORT.yaml.load(text, Loader=REPORT.yaml.BaseLoader)
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertNotIn("secrets.", text)
        self.assertNotIn("--agent", text)
        self.assertNotIn("--publish", text)
        self.assertNotIn("kubectl", text)
        pins = json.loads((ROOT / ".github/offboard/actions.json").read_text())
        declared = {pin["repository"] + "@" + pin["commit"] for pin in pins.values()}
        steps = workflow["jobs"]["report"]["steps"]
        self.assertEqual({step["uses"] for step in steps if "uses" in step}, declared)
        checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
        self.assertEqual(checkout["with"]["persist-credentials"], "false")

    def test_current_master_uses_kubequest_paths_and_legacy_identities(self):
        scope = json.loads((ROOT / ".github/offboard/scope.json").read_text())
        self.assertIn("cka-labprod", scope["applications"])
        self.assertIn("apps/gitops/clusters/labprod/kubequest.yaml", scope["files"])
        self.assertTrue(all("apps/workloads/cka/" not in p for p in scope["directories"]))


if __name__ == "__main__":
    unittest.main()
