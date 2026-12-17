"""Format concise PR triage comments and upsert them idempotently via GitHub REST API."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from .classifier import LABEL_BUG, LABEL_ENV, LABEL_FLAKE, TriageResult
from .report import FailureCase, ParsedReport

COMMENT_MARKER = "<!-- probe-triage:v1 -->"

BADGES = {
    LABEL_BUG: "🔴 **Real Bug**",
    LABEL_FLAKE: "🟡 **Flake**",
    LABEL_ENV: "🟠 **Env**",
}


def _short_name(path: str | None) -> str:
    if not path:
        return "—"
    return Path(path).name


def format_pr_comment(
    report: ParsedReport,
    triaged: list[tuple[FailureCase, TriageResult]],
    *,
    run_url: str | None = None,
    artifact_url: str | None = None,
    include_sla_note: bool = True,
) -> str:
    bug_count = sum(1 for _, t in triaged if t.label == LABEL_BUG)
    flake_count = sum(1 for _, t in triaged if t.label == LABEL_FLAKE)
    env_count = sum(1 for _, t in triaged if t.label == LABEL_ENV)

    if bug_count > 0:
        header = f"### 🔴 Probe Triage: {bug_count} Real Bug(s) detected"
    elif flake_count > 0 or env_count > 0:
        header = f"### 🟡 Probe Triage: No real bugs ({flake_count} Flake · {env_count} Env)"
    else:
        header = "### ✅ Probe Triage: All Playwright tests passed"

    lines = [
        COMMENT_MARKER,
        header,
        "",
        f"**Summary:** {report.passed} passed · {report.failed} failed · {report.flaky} flaky · {report.skipped} skipped",
        "",
    ]

    link_base = artifact_url or run_url
    bt = chr(96)
    if triaged:
        lines += [
            "| Test | Triage Label | Trace | Screenshot | Quarantine |",
            "|---|---|---|---|---|",
        ]
        for case, res in triaged[:25]:
            badge = BADGES.get(res.label, res.label)
            if case.trace_path:
                tname = _short_name(case.trace_path)
                trace_cell = f"[{bt}{tname}{bt}]({link_base})" if link_base else f"{bt}{tname}{bt}"
            else:
                trace_cell = "—"
            if case.screenshot_path:
                sname = _short_name(case.screenshot_path)
                shot_cell = f"[{bt}{sname}{bt}]({link_base})" if link_base else f"{bt}{sname}{bt}"
            else:
                shot_cell = "—"
            q_cell = f"{bt}{res.quarantine_tag}{bt}" if res.quarantine_tag else "—"
            safe_title = case.title.replace("|", "\\|")
            lines.append(
                f"| {safe_title}<br><sub>{res.reason} ({res.source}, {res.confidence})</sub> | {badge} | {trace_cell} | {shot_cell} | {q_cell} |"
            )
        lines.append("")

    if include_sla_note:
        lines += [
            "---",
            "🛡️ **Probe Flake-SLA:** Zero false-positive alerts in Slack; broken selectors fixed via PR within **<4 hours** (managed QA: https://manish.assistarmy.in/probe).",
        ]

    return "\n".join(lines) + "\n"


def _gh_request(url: str, token: str, method: str = "GET", body: dict | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "probe-triage/0.1",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return resp.status, (json.loads(raw) if raw else None)


def upsert_pr_comment(
    body: str,
    *,
    token: str | None = None,
    repo: str | None = None,
    pr_number: str | int | None = None,
    api_url: str | None = None,
) -> dict[str, object]:
    """Create or update the single Probe Triage PR comment idempotently."""
    token = token or os.environ.get("GITHUB_TOKEN")
    repo = repo or os.environ.get("GITHUB_REPOSITORY")
    api_url = (api_url or os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")

    if pr_number is None:
        ref = os.environ.get("GITHUB_REF", "")
        if ref.startswith("refs/pull/"):
            pr_number = ref.split("/")[2]

    if not (token and repo and pr_number):
        return {"ok": False, "action": "skipped", "reason": "missing_github_context"}

    list_url = f"{api_url}/repos/{repo}/issues/{pr_number}/comments?per_page=100"
    try:
        _, existing = _gh_request(list_url, token, method="GET")
        comment_id: int | None = None
        if isinstance(existing, list):
            for item in existing:
                if isinstance(item, dict) and COMMENT_MARKER in str(item.get("body", "")):
                    comment_id = int(item["id"])
                    break

        if comment_id is not None:
            patch_url = f"{api_url}/repos/{repo}/issues/comments/{comment_id}"
            status, payload = _gh_request(patch_url, token, method="PATCH", body={"body": body})
            return {"ok": status in (200, 201), "action": "updated", "comment_id": comment_id, "status": status, "payload": payload}

        post_url = f"{api_url}/repos/{repo}/issues/{pr_number}/comments"
        status, payload = _gh_request(post_url, token, method="POST", body={"body": body})
        new_id = payload.get("id") if isinstance(payload, dict) else None
        return {"ok": status in (200, 201), "action": "created", "comment_id": new_id, "status": status, "payload": payload}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "action": "error", "reason": str(exc)}
