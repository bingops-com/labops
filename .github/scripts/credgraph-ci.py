#!/usr/bin/env python3
"""Report-only credential audit; only validated aggregate counts may leave the runner."""

import argparse
import base64
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from urllib import error, parse, request

REPOSITORY = "bingops-com/labops"
BASE = "master"
BRANCH = "automation/credgraph-report"
REPORT_PATH = "credential-reports/credgraph.json"
STATUSES = ("OK", "OVERPRIVILEGED", "INSUFFICIENT", "MISSING", "EXPIRING",
            "EXPIRED", "UNUSED_CANDIDATE", "UNKNOWN")
CONFIRMED = ("INSUFFICIENT", "MISSING", "EXPIRING", "EXPIRED")
CANDIDATES = ("OVERPRIVILEGED", "UNUSED_CANDIDATE")
PRIVATE_FILES = ("discover.json", "audit.json", "plan.json")


class SafeError(Exception):
    """Fixed errors only: never echo report contents, URLs or transport details."""


def canonical(value):
    return json.dumps(value, sort_keys=True, indent=2) + "\n"


def private_directory(path):
    try:
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
            raise SafeError("Detailed reports require a private owned directory (0700).")
    except OSError as exc:
        raise SafeError("Private report directory is unavailable.") from exc


def load_json(path, private=False):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
            raise SafeError("Invalid report file.")
        if private:
            private_directory(path.parent)
            if path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid():
                raise SafeError("Detailed report permissions must be private (0600).")
        value = json.loads(path.read_text())
        if not isinstance(value, dict):
            raise SafeError("Invalid report structure.")
        return value
    except (OSError, ValueError, UnicodeError) as exc:
        raise SafeError("Cannot read report JSON; contents omitted.") from exc


def counts_report(counts, complete):
    if set(counts) != set(STATUSES) or type(complete) is not bool:
        raise SafeError("Invalid aggregate coverage.")
    if any(type(n) is not int or n < 0 or n > 10_000_000 for n in counts.values()):
        raise SafeError("Invalid aggregate count.")
    value = {
        "version": 2, "mode": "report-only", "execution": "blocked",
        "counts": {s: counts[s] for s in STATUSES},
        "confirmed_findings": sum(counts[s] for s in CONFIRMED),
        "review_candidates": sum(counts[s] for s in CANDIDATES),
        "coverage": {"unknown_findings": counts["UNKNOWN"], "inventory_complete": complete},
    }
    # Deduplicate public counts, never hashes of private identity/permission data.
    value["fingerprint"] = hashlib.sha256(canonical(value).encode()).hexdigest()
    return value


def aggregate(audit):
    if not isinstance(audit.get("findings"), list) or not isinstance(audit.get("snapshot"), dict):
        raise SafeError("Incomplete audit; no clean result can be concluded.")
    counts = Counter({s: 0 for s in STATUSES})
    for finding in audit["findings"]:
        if not isinstance(finding, dict) or finding.get("status") not in STATUSES:
            raise SafeError("Unknown audit status.")
        counts[finding["status"]] += 1
    # No names, IDs, sources, messages, grants, actions or provider payloads survive.
    return counts_report(counts, audit["snapshot"].get("complete"))


def load_public(directory):
    value = load_json(directory / "aggregate.json")
    if not isinstance(value.get("counts"), dict) or not isinstance(value.get("coverage"), dict):
        raise SafeError("Invalid aggregate schema.")
    expected = counts_report(value["counts"], value["coverage"].get("inventory_complete"))
    if canonical(value) != canonical(expected):
        raise SafeError("Public report is not an exact aggregate-only schema.")
    return expected


def unknown_coverage(value):
    return value["coverage"]["unknown_findings"] > 0 or not value["coverage"]["inventory_complete"]


def actionable(value):
    return value["confirmed_findings"] > 0 or value["review_candidates"] > 0


def summary(value):
    lines = ["## CredGraph aggregate report", "",
             f"Confirmed findings: **{value['confirmed_findings']}**.",
             f"Review candidates: **{value['review_candidates']}** (not confirmed excess or disuse).",
             f"UNKNOWN coverage findings: **{value['coverage']['unknown_findings']}**.",
             "Inventory collection: **" + ("complete" if value["coverage"]["inventory_complete"] else "incomplete") + "**.",
             "", "| Status | Findings |", "| --- | ---: |"]
    lines += [f"| {s} | {value['counts'][s]} |" for s in STATUSES]
    lines += ["", "UNKNOWN is missing evidence, not a confirmed issue or an all-clear.",
              "Only aggregate counts are public. Detailed reports remain private and are not uploaded.",
              "Real credential execution is blocked. Publication and Discord each require explicit opt-in.", ""]
    return "\n".join(lines)


def output(name, value):
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as target:
            target.write(f"{name}={value}\n")


def prepare(directory, public_directory):
    private_directory(directory)
    private = directory.resolve()
    public = public_directory.resolve()
    if private == public or private in public.parents or public in private.parents or public_directory.is_symlink():
        raise SafeError("Private and public report directories must be disjoint.")
    value = aggregate(load_json(directory / "audit.json", private=True))
    public_directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = public_directory / "aggregate.json"
    if target.is_symlink():
        raise SafeError("Public report symlink refused.")
    target.write_text(canonical(value))
    for key, enabled in (("has_confirmed_findings", value["confirmed_findings"] > 0),
                         ("has_review_candidates", value["review_candidates"] > 0),
                         ("has_unknown_coverage", unknown_coverage(value))):
        output(key, "true" if enabled else "false")
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as target:
            target.write(summary(value))


def cleanup(directory):
    if not directory.exists():
        return
    private_directory(directory)
    for name in PRIVATE_FILES:
        path = directory / name
        if path.is_symlink():
            raise SafeError("Private report symlink refused.")
        path.unlink(missing_ok=True)
    # Never recursively remove an arbitrary path or copy leftover files to artifacts.
    if not any(directory.iterdir()):
        directory.rmdir()


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_json(url, method, payload=None, token=None, allow_404=False):
    headers = {"Accept": "application/vnd.github+json", "Content-Type": "application/json",
               "User-Agent": "labops-credgraph", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        data = None if payload is None else json.dumps(payload).encode()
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


def opted_in(operation):
    flag = {"publish": "CREDGRAPH_PUBLISH_PR", "notify": "CREDGRAPH_NOTIFY_DISCORD"}[operation]
    return (os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and os.environ.get("GITHUB_REF") == "refs/heads/master"
            and os.environ.get("GITHUB_REPOSITORY") == REPOSITORY
            and os.environ.get(flag) == "true")


def publish(directory, api=None):
    if not opted_in("publish"):
        output("changed", "false")
        print("Report-only: PR publication is disabled.")
        return
    url = run_url()
    value = load_public(directory)
    if not actionable(value):
        output("changed", "false")
        print("No confirmed findings or review candidates; UNKNOWN remains coverage only.")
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
        if comparison.get("total_commits", 0) > 100 or any(f.get("filename") != REPORT_PATH for f in comparison.get("files", [])):
            raise SafeError("Automation branch has unrelated changes; manual review required.")
    path = "contents/" + REPORT_PATH
    existing = api("GET", path + "?ref=" + parse.quote(BRANCH, safe=""), allow_404=True)
    text = canonical(value)
    changed = existing is None
    if existing is not None:
        try:
            changed = base64.b64decode(existing["content"]).decode() != text
        except (KeyError, ValueError, UnicodeError) as exc:
            raise SafeError("Existing aggregate report is unreadable.") from exc
    if changed:
        update = {"message": "chore(security): publish opted-in aggregate audit counts", "branch": BRANCH,
                  "content": base64.b64encode(text.encode()).decode()}
        if existing is not None:
            update["sha"] = existing["sha"]
        api("PUT", path, update)
    query = parse.urlencode({"state": "open", "base": BASE, "head": "bingops-com:" + BRANCH})
    pulls = api("GET", "pulls?" + query)
    if not isinstance(pulls, list) or len(pulls) > 1:
        raise SafeError("Ambiguous aggregate PR state.")
    if pulls:
        pr_url = pulls[0]["html_url"]
    else:
        body = ("Explicitly opted-in aggregate counts only. Consult private operator reports for diagnosis. "
                "This PR contains no inventory, grants, identities or detailed findings, and authorizes no credential operation.\n\n"
                + summary(value) + "\nAggregate CI report: " + url)
        pr_url = api("POST", "pulls", {"title": "chore(security): review aggregate credential audit counts",
                                      "head": BRANCH, "base": BASE, "body": body, "draft": True})["html_url"]
        changed = True
    if not re.fullmatch(r"https://github\.com/bingops-com/labops/pull/[0-9]+", pr_url):
        raise SafeError("Unexpected PR URL.")
    output("changed", "true" if changed else "false")
    output("pr_url", pr_url)


def notify(directory, send=None):
    if not opted_in("notify"):
        print("Report-only: Discord notification is disabled.")
        return
    url = run_url()
    webhook = os.environ.get("CREDGRAPH_DISCORD_WEBHOOK", "")
    if not webhook:
        print("Discord notification is not configured.")
        return
    if not re.fullmatch(r"https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+", webhook):
        raise SafeError("Discord webhook destination refused; URL omitted.")
    if os.environ.get("CREDGRAPH_AUDIT_RESULT", "success") == "failure":
        content = f"CredGraph aggregate report\nAudit unavailable; confirmed findings not established.\n{url}"
    else:
        value = load_public(directory)
        content = (f"CredGraph aggregate report\nConfirmed findings: {value['confirmed_findings']}"
                   f"\nReview candidates: {value['review_candidates']}"
                   f"\nUNKNOWN coverage findings: {value['coverage']['unknown_findings']}"
                   "\nInventory collection: " + ("complete" if value["coverage"]["inventory_complete"] else "incomplete")
                   + "\nUNKNOWN is missing evidence, not a confirmed issue or an all-clear.\n" + url)
    pr_url = os.environ.get("CREDGRAPH_PR_URL", "")
    if pr_url:
        if not re.fullmatch(r"https://github\.com/bingops-com/labops/pull/[0-9]+", pr_url):
            raise SafeError("Unexpected PR URL.")
        content += "\nAggregate review: " + pr_url
    payload = {"content": content, "allowed_mentions": {"parse": []}}
    if send is None:
        send = lambda destination, body: http_json(destination, "POST", body)
    send(webhook, payload)
    print("Opted-in aggregate Discord notification sent.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "publish", "notify", "cleanup"))
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--public-directory", type=Path)
    args = parser.parse_args()
    try:
        if args.operation == "prepare":
            if args.public_directory is None:
                raise SafeError("A disjoint public aggregate directory is required.")
            prepare(args.directory, args.public_directory)
        else:
            {"publish": publish, "notify": notify, "cleanup": cleanup}[args.operation](args.directory)
    except SafeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception:
        print("CredGraph integration failed; unsafe diagnostic details omitted.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
