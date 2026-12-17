import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

from probe_triage.classifier import LABEL_BUG, LABEL_ENV, LABEL_FLAKE, classify_failure
from probe_triage.report import FailureCase


def _case(**kw):
    defaults = dict(
        test_key="tests/checkout.spec.ts::checkout > pays",
        title="checkout > pays",
        file="tests/checkout.spec.ts",
        outcome="unexpected",
        passed_on_retry=False,
        attempts=2,
        errors=[],
        trace_path="test-results/checkout/trace.zip",
        screenshot_path="test-results/checkout/test-failed-1.png",
    )
    defaults.update(kw)
    return FailureCase(**defaults)


def test_classifies_retry_pass_as_flake_with_quarantine_tag():
    res = classify_failure(_case(outcome="flaky", passed_on_retry=True, errors=["Timeout 30000ms exceeded"]))
    assert res.label == LABEL_FLAKE
    assert res.confidence == "high"
    assert res.quarantine_tag == "quarantine:flake"


def test_classifies_dom_detached_as_flake():
    res = classify_failure(_case(errors=["locator.click: Element was detached from the DOM"]))
    assert res.label == LABEL_FLAKE
    assert res.quarantine_tag == "quarantine:flake"


def test_classifies_gateway_502_as_env():
    res = classify_failure(_case(errors=["page.goto: 502 Bad Gateway on staging.example.com"]))
    assert res.label == LABEL_ENV
    assert res.quarantine_tag is None


def test_classifies_assertion_mismatch_as_real_bug():
    res = classify_failure(_case(errors=["Error: expect(received).toHaveText\nExpected string: \"$49\"\nReceived string: \"$0\""]))
    assert res.label == LABEL_BUG
    assert res.confidence == "high"
    assert res.quarantine_tag is None


def test_kev_endpoint_override_and_fallback():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"label": LABEL_FLAKE, "confidence": "high", "reason": "Kev-4B calibrated"}).encode())
        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        res = classify_failure(_case(errors=["unknown error"]), kev_url=f"http://127.0.0.1:{port}/triage")
        assert res.source == "kev"
        assert res.label == LABEL_FLAKE
        assert res.quarantine_tag == "quarantine:flake"
    finally:
        srv.shutdown()

    # Unreachable Kev URL falls back cleanly to heuristic
    fallback = classify_failure(_case(errors=["503 Service Unavailable"]), kev_url="http://127.0.0.1:1/unreachable")
    assert fallback.source == "heuristic"
    assert fallback.label == LABEL_ENV
