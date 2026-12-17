import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

from probe_triage.classifier import classify_failure
from probe_triage.commenter import COMMENT_MARKER, format_pr_comment, upsert_pr_comment
from probe_triage.report import parse_playwright_json


SAMPLE_PW_JSON = {
    "suites": [
        {
            "title": "checkout.spec.ts",
            "file": "tests/checkout.spec.ts",
            "specs": [
                {
                    "title": "charges card and shows receipt",
                    "file": "tests/checkout.spec.ts",
                    "tests": [
                        {
                            "status": "unexpected",
                            "results": [
                                {
                                    "status": "failed",
                                    "errors": [{"message": 'Expected string: "Receipt #"\nReceived string: "500 Internal Server Error"'}],
                                    "attachments": [
                                        {"name": "trace", "contentType": "application/zip", "path": "test-results/checkout/trace.zip"},
                                        {"name": "screenshot", "contentType": "image/png", "path": "test-results/checkout/test-failed-1.png"},
                                    ],
                                }
                            ],
                        }
                    ],
                },
                {
                    "title": "opens promo drawer",
                    "file": "tests/checkout.spec.ts",
                    "tests": [
                        {
                            "status": "flaky",
                            "results": [
                                {
                                    "status": "failed",
                                    "errors": [{"message": "Element is not stable"}],
                                    "attachments": [
                                        {"name": "trace", "contentType": "application/zip", "path": "test-results/promo/trace.zip"},
                                    ],
                                },
                                {"status": "passed", "errors": [], "attachments": []},
                            ],
                        }
                    ],
                },
                {
                    "title": "renders pricing",
                    "file": "tests/checkout.spec.ts",
                    "tests": [{"status": "expected", "results": [{"status": "passed", "errors": [], "attachments": []}]}],
                },
            ],
        }
    ]
}


def test_parse_and_format_comment_contains_all_required_elements(tmp_path):
    rpt_file = tmp_path / "results.json"
    rpt_file.write_text(json.dumps(SAMPLE_PW_JSON), encoding="utf-8")

    parsed = parse_playwright_json(rpt_file)
    assert parsed.passed == 1
    assert parsed.failed == 1
    assert parsed.flaky == 1

    triaged = [(c, classify_failure(c)) for c in parsed.failures]
    md = format_pr_comment(parsed, triaged, artifact_url="https://github.com/acme/app/actions/runs/99")

    bt = chr(96)
    assert COMMENT_MARKER in md
    assert "🔴 **Real Bug**" in md
    assert "🟡 **Flake**" in md
    assert f"[{bt}trace.zip{bt}](https://github.com/acme/app/actions/runs/99)" in md
    assert f"[{bt}test-failed-1.png{bt}](https://github.com/acme/app/actions/runs/99)" in md
    assert f"{bt}quarantine:flake{bt}" in md
    assert "<4 hours" in md


def test_upsert_pr_comment_is_idempotent():
    comments: list[dict] = []
    calls: list[tuple[str, str]] = []

    class FakeGitHub(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(("GET", self.path))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(comments).encode())

        def do_POST(self):
            calls.append(("POST", self.path))
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode())
            item = {"id": 42, "body": body["body"]}
            comments.append(item)
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(item).encode())

        def do_PATCH(self):
            calls.append(("PATCH", self.path))
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode())
            comments[0]["body"] = body["body"]
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(comments[0]).encode())

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), FakeGitHub)
    base_url = f"http://127.0.0.1:{srv.server_address[1]}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        r1 = upsert_pr_comment(f"{COMMENT_MARKER}\nfirst run", token="tok", repo="acme/app", pr_number=7, api_url=base_url)
        assert r1["ok"] is True and r1["action"] == "created" and r1["comment_id"] == 42

        r2 = upsert_pr_comment(f"{COMMENT_MARKER}\nsecond run", token="tok", repo="acme/app", pr_number=7, api_url=base_url)
        assert r2["ok"] is True and r2["action"] == "updated" and r2["comment_id"] == 42

        assert len(comments) == 1
        assert "second run" in comments[0]["body"]
        assert [c[0] for c in calls] == ["GET", "POST", "GET", "PATCH"]
    finally:
        srv.shutdown()
