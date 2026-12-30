#!/usr/bin/env python3
"""Constrained report handling, review PRs and Discord counts; no credential writes."""

import argparse
import base64
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib import error, parse, request


REPOSITORY = "bingops-com/labops"
BASE = "master"
BRANCH = "automation/credgraph-remediation"
PLAN_PATH = "credential-plans/credgraph.json"
STATUSES = ("OK", "OVERPRIVILEGED", "INSUFFICIENT", "MISSING", "EXPIRING",
            "EXPIRED", "UNUSED_CANDIDATE", "UNKNOWN")
IDENTIFIER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}\Z")
TARGET = re.compile(r"(?:ghcr.io/)?[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+\Z")
REASONS = {
    "create_credential_or_location": [
        "Confirm the exact secret location and issuer identity before creating anything.",
        "Use the existing issuer and SecretZero or ESO for supported secure distribution.",
        "Personal PAT creation is human-assisted; prefer short-lived GitHub App credentials.",
    ],
    "review_rotation": [
        "Confirm issuer-reported expiry against the explicitly registered identity.",
        "Generate a replacement with an existing supported lifecycle tool, distribute securely, and verify every consumer.",
        "Revoke the old credential only after successful verification and explicit approval.",
    ],
    "review_scope_reduction": [
        "Review unresolved and external consumers before changing scopes.",
        "Treat proposed grants as inferred candidates, never verified runtime requirements.",
    ],
    "diagnose_identity_or_access_boundary": [
        "Distinguish invalid identity, missing repository permissions and GHCR package Actions access.",
        "Inspect GHCR Manage Actions access separately; rotating a dispatch PAT does not fix that boundary.",
    ],
    "review_unused_candidate": [
        "Check external consumers and usage retention; static absence never authorizes removal.",
    ],
    "resolve_unknown_dependency": [
        "Register the credential-to-secret binding explicitly without reading its stored value.",
        "Obtain authorized metadata and resolve dynamic references before making changes.",
    ],
}


class SafeError(Exception):
    """Only fixed, non-sensitive error messages may reach logs."""


def load_json(path):
    try:
        if path.is_symlink() or path.stat().st_size > 32 * 1024 * 1024:
            raise SafeError("Invalid report file.")
        value = json.loads(path.read_text())
        if not isinstance(value, dict):
            raise SafeError("Invalid report structure.")
        return value
    except (OSError, ValueError, UnicodeError) as exc:
        raise SafeError("Cannot read report JSON; input contents are never echoed.") from exc


def identifier(value, optional=False):
    if optional and value == "":
        return value
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise SafeError("Invalid metadata identifier.")
    return value


def permissions(items):
    result = []
    for item in items or []:
        if not isinstance(item, dict):
            raise SafeError("Invalid permission metadata.")
        target = item.get("target", "")
        if not isinstance(target, str) or not (target == "*" or TARGET.fullmatch(target)):
            raise SafeError("Invalid permission target.")
        if item.get("level") not in ("read", "write", "admin"):
            raise SafeError("Invalid permission level.")
        result.append({"target": target, "name": identifier(item.get("name")), "level": item["level"]})
    return sorted(result, key=lambda p: (p["target"], p["name"], p["level"]))


def canonical(value):
    return json.dumps(value, sort_keys=True, indent=2) + "\n"


def sources(items):
    result = []
    for source in items or []:
        if not isinstance(source, str) or not re.fullmatch(r"[A-Za-z0-9_./:@-]{1,2048}", source):
            raise SafeError("Invalid metadata source.")
        result.append(source)
    return sorted(set(result))


def proposal(audit, plan):
    if not isinstance(audit.get("findings"), list) or not isinstance(plan.get("actions"), list):
        raise SafeError("Incomplete audit or plan; no clean result can be concluded.")
    if plan.get("provider") != "github" or plan.get("rotation") is not False:
        raise SafeError("Only manual GitHub review proposals are accepted.")
    counts = Counter({status: 0 for status in STATUSES})
    findings = []
    for finding in audit.get("findings", []):
        status = finding.get("status")
        if status not in STATUSES:
            raise SafeError("Unknown audit status.")
        counts[status] += 1
        if status == "OK":
            continue
        # Never copy arbitrary diagnostic messages, scripts or response text.
        findings.append({"status": status, "code": identifier(finding.get("code")),
                         "credential": identifier(finding.get("credential", ""), optional=True),
                         "evidence_sources": sources(e.get("source") for e in finding.get("evidence", []))})
    actions = []
    for action in plan.get("actions", []):
        if action.get("operation") != "manual" or action.get("reason") not in REASONS:
            raise SafeError("Executable or unsupported action refused.")
        reason = action["reason"]
        actions.append({"operation": "manual", "reason": reason,
                        "credential": identifier(action.get("credential", ""), optional=True),
                        "inferred_requirements": permissions(action.get("inferred_requirements")),
                        "proposed_grants": permissions(action.get("proposed_grants")),
                        "reported_grants": permissions(action.get("grants")),
                        "consumers": sources(action.get("consumers")),
                        "secret_locations": sources(action.get("locations")),
                        "steps": REASONS[reason]})
    # Counts/identifiers/requirements are stable across scans; timestamps and source
    # digests belong in run artifacts, not in daily PR commits or deduplication.
    unique_findings = {canonical(f): f for f in findings}
    value = {"version": 1, "mode": "manual-review", "repository": REPOSITORY,
             "execution": "blocked", "counts": dict(counts),
             "findings": [unique_findings[k] for k in sorted(unique_findings)],
             "actions": sorted(actions, key=canonical),
             "verification": [
                 "Review the source evidence in the linked workflow artifacts; collection success is not an all-clear.",
                 "GitHub secret presence does not verify its stored identity, validity or expiration.",
                 "This proposal does not authorize rotation or broaden permissions. Regenerate a fresh exact plan before supported execution.",
             ]}
    value["fingerprint"] = hashlib.sha256(canonical(value).encode()).hexdigest()
    return value


def summary(value):
    lines = ["## CredGraph credential audit", "", "| Status | Findings |", "| --- | ---: |"]
    lines += [f"| {status} | {value['counts'][status]} |" for status in STATUSES]
    lines += ["", "UNKNOWN means unverified coverage, not a missing or healthy credential.",
              "Review artifacts for evidence. Remediation is manual and requires review.", ""]
    return "\n".join(lines)


def output(name, value):
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as target:
            target.write(f"{name}={value}\n")


def prepare(directory):
    value = proposal(load_json(directory / "audit.json"), load_json(directory / "plan.json"))
    (directory / "proposal.json").write_text(canonical(value))
    output("needs_attention", "true" if value["findings"] else "false")
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as target:
            target.write(summary(value))


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(url, method, payload=None, token=None, allow_404=False):
    headers = {"Accept": "application/vnd.github+json", "Content-Type": "application/json",
               "User-Agent": "labops-credgraph", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None if payload is None else json.dumps(payload).encode()
    try:
        req = request.Request(url, data=data, headers=headers, method=method)
        with request.build_opener(NoRedirect()).open(req, timeout=20) as response:
            body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise SafeError("Response limit exceeded.")
        return json.loads(body) if body else None
    except error.HTTPError as exc:
        if allow_404 and exc.code == 404:
            return None
        raise SafeError(f"Remote operation failed (HTTP {exc.code}); response body omitted.") from exc
    except (OSError, ValueError) as exc:
        raise SafeError("Remote operation failed; transport details omitted.") from exc


def run_url():
    if os.environ.get("GITHUB_REPOSITORY") != REPOSITORY:
        raise SafeError("Repository is not allowlisted.")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not re.fullmatch(r"[0-9]+", run_id):
        raise SafeError("Invalid workflow run ID.")
    return f"https://github.com/{REPOSITORY}/actions/runs/{run_id}"


def trusted_context():
    if os.environ.get("GITHUB_REF") != "refs/heads/master" or os.environ.get("GITHUB_EVENT_NAME") not in ("push", "schedule", "workflow_dispatch"):
        raise SafeError("Writes and notifications require a trusted default-branch event.")
    return run_url()


def publish(directory, api=None):
    url = trusted_context()
    value = proposal(load_json(directory / "audit.json"), load_json(directory / "plan.json"))
    if not value["findings"]:
        output("changed", "false")
        return
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise SafeError("PR token is unavailable.")
    if api is None:
        def api(method, path, payload=None, allow_404=False):
            return http_json(f"https://api.github.com/repos/{REPOSITORY}/{path}", method, payload, token, allow_404)
    base = api("GET", "git/ref/heads/" + BASE)["object"]["sha"]
    head = api("GET", "git/ref/heads/" + BRANCH, allow_404=True)
    if head is None:
        api("POST", "git/refs", {"ref": "refs/heads/" + BRANCH, "sha": base})
    else:
        comparison = api("GET", "compare/" + BASE + "..." + BRANCH)
        if comparison.get("total_commits", 0) > 100 or any(f.get("filename") != PLAN_PATH for f in comparison.get("files", [])):
            raise SafeError("Automation branch has unrelated changes; manual review required.")
    path = "contents/" + PLAN_PATH
    existing = api("GET", path + "?ref=" + parse.quote(BRANCH, safe=""), allow_404=True)
    text = canonical(value)
    changed = existing is None
    if existing is not None:
        try:
            changed = base64.b64decode(existing["content"], validate=False).decode() != text
        except (KeyError, ValueError, UnicodeError) as exc:
            raise SafeError("Existing proposal is unreadable; manual review required.") from exc
    if changed:
        update = {"message": "chore(security): propose credential remediation", "branch": BRANCH,
                  "content": base64.b64encode(text.encode()).decode()}
        if existing is not None:
            update["sha"] = existing["sha"]
        api("PUT", path, update)
    query = parse.urlencode({"state": "open", "base": BASE, "head": "bingops-com:" + BRANCH})
    pulls = api("GET", "pulls?" + query)
    if not isinstance(pulls, list) or len(pulls) > 1:
        raise SafeError("Ambiguous remediation PR state; manual review required.")
    if pulls:
        pr_url = pulls[0]["html_url"]
    else:
        body = ("Credential findings require review. The only proposed file is a metadata-only manual plan; "
                "merging it does not rotate, create, revoke or broaden any credential.\n\n" + summary(value) +
                "\nEvidence and timestamps: " + url +
                f"\n\nLatest reports: https://github.com/{REPOSITORY}/actions/workflows/credgraph.yml" +
                "\n\nUse SecretZero/ESO for supported lifecycle work. Personal PAT creation and unsupported GHCR changes remain manual.")
        pr = api("POST", "pulls", {"title": "chore(security): review credential findings", "head": BRANCH, "base": BASE, "body": body})
        pr_url = pr["html_url"]
        changed = True
    if not re.fullmatch(r"https://github\.com/bingops-com/labops/pull/[0-9]+", pr_url):
        raise SafeError("Unexpected PR URL.")
    output("changed", "true" if changed else "false")
    output("pr_url", pr_url)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as target:
            target.write(f"\nResolution review: {pr_url}\n")


def notify(directory, send=None):
    url = trusted_context()
    webhook = os.environ.get("CREDGRAPH_DISCORD_WEBHOOK", "")
    if not webhook:
        print("Discord notification is not configured; review the workflow summary and PR.")
        return
    if not re.fullmatch(r"https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+", webhook):
        raise SafeError("Discord webhook destination refused; URL omitted.")
    pr_url = os.environ.get("CREDGRAPH_PR_URL", "")
    if pr_url and not re.fullmatch(r"https://github\.com/bingops-com/labops/pull/[0-9]+", pr_url):
        raise SafeError("Unexpected PR URL.")
    if os.environ.get("CREDGRAPH_AUDIT_RESULT", "success") == "failure":
        content = f"CredGraph / {REPOSITORY}\nAudit indisponible : aucun diagnostic de presence ou de validite ne peut etre conclu.\n{url}"
    else:
        value = proposal(load_json(directory / "audit.json"), load_json(directory / "plan.json"))
        if not value["findings"]:
            return
        counts = ", ".join(f"{s}: {value['counts'][s]}" for s in STATUSES if s != "OK" and value["counts"][s])
        content = f"CredGraph / {REPOSITORY}\n{counts}\nUNKNOWN = couverture non verifiee.\n{url}"
        content += "\nPR de resolution : " + pr_url if pr_url else "\nCreation de PR bloquee : consulter le workflow."
    content += "\nRotation reelle bloquee ; revue et outil de cycle de vie requis."
    payload = {"content": content, "allowed_mentions": {"parse": []}}
    if send is None:
        send = lambda destination, body: http_json(destination, "POST", body)
    send(webhook, payload)
    print("Discord notification sent (counts and review links only).")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "publish", "notify"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    try:
        {"prepare": prepare, "publish": publish, "notify": notify}[args.operation](args.directory)
    except SafeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception:
        print("CredGraph integration failed; unsafe diagnostic details omitted.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
