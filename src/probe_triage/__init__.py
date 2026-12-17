"""MIT-licensed in-PR Playwright failure triage commenter."""
from .classifier import LABEL_BUG, LABEL_ENV, LABEL_FLAKE, TriageResult, classify_failure
from .commenter import COMMENT_MARKER, format_pr_comment, upsert_pr_comment
from .report import FailureCase, ParsedReport, parse_playwright_json

__all__ = [
    "COMMENT_MARKER",
    "FailureCase",
    "LABEL_BUG",
    "LABEL_ENV",
    "LABEL_FLAKE",
    "ParsedReport",
    "TriageResult",
    "classify_failure",
    "format_pr_comment",
    "parse_playwright_json",
    "upsert_pr_comment",
]
