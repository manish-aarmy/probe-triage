"""Parse Playwright JSON reporter output into structured failure cases."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class FailureCase:
    test_key: str
    title: str
    file: str
    outcome: str  # unexpected | flaky | expected | skipped
    passed_on_retry: bool
    attempts: int
    errors: list[str] = field(default_factory=list)
    trace_path: str | None = None
    screenshot_path: str | None = None


@dataclass
class ParsedReport:
    passed: int
    failed: int
    flaky: int
    skipped: int
    failures: list[FailureCase]


def _extract_attachments(results: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    trace_path: str | None = None
    screenshot_path: str | None = None
    for res in reversed(results):
        for att in res.get("attachments", []) or []:
            name = str(att.get("name", "")).lower()
            ctype = str(att.get("contentType", "")).lower()
            path = att.get("path")
            if not path:
                continue
            if not trace_path and ("trace" in name or str(path).endswith(".zip")):
                trace_path = str(path)
            if not screenshot_path and ("screenshot" in name or ctype.startswith("image/") or str(path).endswith(".png")):
                screenshot_path = str(path)
    return trace_path, screenshot_path


def _extract_errors(results: list[dict[str, Any]]) -> list[str]:
    errs: list[str] = []
    for res in results:
        if res.get("status") in ("failed", "timedOut", "interrupted"):
            for err in res.get("errors", []) or []:
                msg = err.get("message") or err.get("stack") or ""
                if msg:
                    errs.append(str(msg).strip())
            if res.get("error"):
                msg = res["error"].get("message") or res["error"].get("stack") or ""
                if msg and msg not in errs:
                    errs.append(str(msg).strip())
    return errs


def _walk_suites(suites: list[dict[str, Any]], parent_titles: list[str], out: list[FailureCase], counts: dict[str, int]) -> None:
    for suite in suites:
        s_title = suite.get("title") or ""
        s_file = suite.get("file") or ""
        titles = [*parent_titles, s_title] if s_title else list(parent_titles)

        for spec in suite.get("specs", []) or []:
            spec_title = spec.get("title") or ""
            spec_file = spec.get("file") or s_file
            full_title = " > ".join([t for t in [*titles, spec_title] if t])
            for test in spec.get("tests", []) or []:
                results = test.get("results", []) or []
                status = test.get("status") or ""
                statuses = [r.get("status") for r in results]
                has_pass = "passed" in statuses
                has_fail = any(st in ("failed", "timedOut", "interrupted") for st in statuses)

                if status == "skipped" or (statuses and all(st == "skipped" for st in statuses)):
                    counts["skipped"] += 1
                    continue
                if status == "flaky" or (has_pass and has_fail):
                    counts["flaky"] += 1
                    trace_p, shot_p = _extract_attachments(results)
                    out.append(FailureCase(
                        test_key=f"{spec_file}::{full_title}",
                        title=full_title,
                        file=spec_file,
                        outcome="flaky",
                        passed_on_retry=True,
                        attempts=len(results),
                        errors=_extract_errors(results),
                        trace_path=trace_p,
                        screenshot_path=shot_p,
                    ))
                elif status == "unexpected" or has_fail:
                    counts["failed"] += 1
                    trace_p, shot_p = _extract_attachments(results)
                    out.append(FailureCase(
                        test_key=f"{spec_file}::{full_title}",
                        title=full_title,
                        file=spec_file,
                        outcome="unexpected",
                        passed_on_retry=False,
                        attempts=len(results),
                        errors=_extract_errors(results),
                        trace_path=trace_p,
                        screenshot_path=shot_p,
                    ))
                else:
                    counts["passed"] += 1

        _walk_suites(suite.get("suites", []) or [], titles, out, counts)


def parse_playwright_json(path: str | Path) -> ParsedReport:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    counts = {"passed": 0, "failed": 0, "flaky": 0, "skipped": 0}
    failures: list[FailureCase] = []
    _walk_suites(raw.get("suites", []) or [], [], failures, counts)
    return ParsedReport(
        passed=counts["passed"],
        failed=counts["failed"],
        flaky=counts["flaky"],
        skipped=counts["skipped"],
        failures=failures,
    )
