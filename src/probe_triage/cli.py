"""CLI entry point for probe-triage."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .classifier import classify_failure
from .commenter import format_pr_comment, upsert_pr_comment
from .report import parse_playwright_json


def _load_quarantine(path: str | None) -> set[str]:
    if not path:
        return set()
    p = Path(path)
    if not p.exists():
        return set()
    return {line.strip() for line in p.read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")}


def _default_run_url() -> str | None:
    srv = os.environ.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY")
    run_id = os.environ.get("GITHUB_RUN_ID")
    if repo and run_id:
        return f"{srv}/{repo}/actions/runs/{run_id}"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="probe-triage", description="In-PR Playwright failure triage commenter")
    parser.add_argument("--report", required=True, help="Path to Playwright JSON report")
    parser.add_argument("--quarantine-file", default=".probe/quarantine.txt", help="Optional quarantine file")
    parser.add_argument("--run-url", default=None, help="GitHub Actions run URL")
    parser.add_argument("--artifact-url", default=None, help="Artifact download URL")
    parser.add_argument("--kev-url", default=None, help="Optional Kev triage API URL")
    parser.add_argument("--post-comment", action="store_true", help="Upsert PR comment via GitHub API")
    parser.add_argument("--write-summary", action="store_true", help="Append markdown to GITHUB_STEP_SUMMARY")
    parser.add_argument("--no-sla-note", action="store_true", help="Omit <4-hr flake-fix SLA footer")
    args = parser.parse_args(argv)

    report = parse_playwright_json(args.report)
    quarantined = _load_quarantine(args.quarantine_file)
    triaged = [
        (case, classify_failure(case, quarantined_keys=quarantined, kev_url=args.kev_url))
        for case in report.failures
    ]

    md = format_pr_comment(
        report,
        triaged,
        run_url=args.run_url or _default_run_url(),
        artifact_url=args.artifact_url,
        include_sla_note=not args.no_sla_note,
    )
    sys.stdout.write(md)

    if args.write_summary and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(md + "\n")

    if args.post_comment:
        res = upsert_pr_comment(md)
        if not res.get("ok") and res.get("action") == "error":
            sys.stderr.write(f"probe-triage: comment error: {res.get('reason')}\n")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
