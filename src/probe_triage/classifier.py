"""Triage Playwright failures into Real Bug, Flake, or Env (Kev + heuristic fallback)."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from .report import FailureCase

LABEL_BUG = "Real Bug"
LABEL_FLAKE = "Flake"
LABEL_ENV = "Env"

ENV_RE = re.compile(
    r"ERR_NAME_NOT_RESOLVED|ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|socket hang up|"
    r"ERR_CONNECTION_(?:REFUSED|RESET|CLOSED|TIMED_OUT)|ERR_INTERNET_DISCONNECTED|"
    r"\b(?:502 Bad Gateway|503 Service Unavailable|504 Gateway Time-?out)\b|"
    r"\b429\b|Too Many Requests|rate limit|Navigation timeout|net::ERR_TIMED_OUT|"
    r"page\.goto: Timeout|browserType\.launch|Executable doesn't exist|ENOSPC|out of memory",
    re.I,
)

FLAKE_RE = re.compile(
    r"detached from the DOM|element was detached|Element is not stable|"
    r"intercepts pointer events|Target page, context or browser has been closed|"
    r"Execution context was destroyed|waiting for locator.*Timeout \d+ms exceeded",
    re.I | re.S,
)

BUG_RE = re.compile(
    r"Expected(?: string| pattern| substring| value)?:\s*.+\n\s*Received(?: string| value)?:\s*.+|"
    r"expect\(received\)\.to(?:Equal|Be|Contain|HaveText|HaveURL|HaveTitle)|"
    r"\b500 Internal Server Error\b|status\s+500",
    re.I,
)


@dataclass
class TriageResult:
    label: str  # Real Bug | Flake | Env
    confidence: str  # high | medium | low
    reason: str
    source: str  # kev | heuristic
    quarantine_tag: str | None = None


def _call_kev(kev_url: str, case: FailureCase, timeout: float = 5.0) -> TriageResult | None:
    payload = json.dumps({
        "test_key": case.test_key,
        "title": case.title,
        "outcome": case.outcome,
        "passed_on_retry": case.passed_on_retry,
        "errors": case.errors[:3],
    }).encode("utf-8")
    req = urllib.request.Request(
        kev_url,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status not in (200, 201):
                return None
            data = json.loads(resp.read().decode("utf-8"))
            label = data.get("label")
            if label not in (LABEL_BUG, LABEL_FLAKE, LABEL_ENV):
                return None
            q_tag = "quarantine:flake" if label == LABEL_FLAKE else None
            return TriageResult(
                label=label,
                confidence=str(data.get("confidence", "high")),
                reason=str(data.get("reason", "Kev triage model")),
                source="kev",
                quarantine_tag=q_tag,
            )
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def classify_failure(
    case: FailureCase,
    *,
    quarantined_keys: set[str] | None = None,
    kev_url: str | None = None,
) -> TriageResult:
    qset = quarantined_keys or set()
    already_quarantined = case.test_key in qset or case.title in qset

    if kev_url:
        kev_res = _call_kev(kev_url, case)
        if kev_res is not None:
            if already_quarantined and not kev_res.quarantine_tag:
                kev_res.quarantine_tag = "quarantined"
            return kev_res

    err_text = "\n".join(case.errors)

    if case.outcome == "flaky" or case.passed_on_retry:
        return TriageResult(
            label=LABEL_FLAKE,
            confidence="high",
            reason="Passed on retry (intermittent failure)",
            source="heuristic",
            quarantine_tag="quarantined" if already_quarantined else "quarantine:flake",
        )

    if ENV_RE.search(err_text):
        return TriageResult(
            label=LABEL_ENV,
            confidence="high",
            reason="Network, gateway 5xx, rate-limit, or runner/nav timeout",
            source="heuristic",
            quarantine_tag="quarantined" if already_quarantined else None,
        )

    if BUG_RE.search(err_text):
        return TriageResult(
            label=LABEL_BUG,
            confidence="high",
            reason="Deterministic assertion mismatch or HTTP 500 across attempts",
            source="heuristic",
            quarantine_tag="quarantined" if already_quarantined else None,
        )

    if FLAKE_RE.search(err_text):
        return TriageResult(
            label=LABEL_FLAKE,
            confidence="medium",
            reason="DOM detached / stability / locator wait timeout signature",
            source="heuristic",
            quarantine_tag="quarantined" if already_quarantined else "quarantine:flake",
        )

    return TriageResult(
        label=LABEL_BUG,
        confidence="low",
        reason="Repeatable failure — confirm trace & screenshot",
        source="heuristic",
        quarantine_tag="quarantined" if already_quarantined else None,
    )
