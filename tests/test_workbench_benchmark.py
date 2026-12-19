import importlib.util
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_workbench.py"


def load_script():
    spec = importlib.util.spec_from_file_location("benchmark_workbench", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class JsonHandler(BaseHTTPRequestHandler):
    status = 200
    body = b'{"ok": true}'

    def do_GET(self):
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *_args):
        pass


def serve(handler):
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def test_probe_reports_bytes_and_success_for_json():
    module = load_script()
    server, origin = serve(JsonHandler)
    try:
        result = module.probe_json(origin + "/ok")
    finally:
        server.shutdown()
        server.server_close()
    assert result["status"] == 200
    assert result["bytes"] == len(JsonHandler.body)
    assert result["error"] is None
    assert result["elapsed_ms"] >= 0


def test_probe_reports_http_and_malformed_errors():
    module = load_script()

    def handler_for(status, body):
        class Handler(JsonHandler):
            pass

        Handler.status = status
        Handler.body = body
        return Handler

    for status, body in ((500, b'{"ok": true}'), (200, b"not-json")):
        server, origin = serve(handler_for(status, body))
        try:
            result = module.probe_json(origin + "/bad")
        finally:
            server.shutdown()
            server.server_close()
        assert result["error"]
        assert result["status"] == status


def test_fixture_counts_and_summary_are_exact(tmp_path):
    module = load_script()
    fixture = module.build_fixture(
        tmp_path / "repo",
        changed_files=3,
        board_items=4,
        board_edits=2,
        review_comments=3,
        traces=2,
    )
    assert fixture["summary"] == {
        "changed_files": 3,
        "board_items": 4,
        "board_changes": 6,
        "review_comments": 3,
        "traces": 2,
    }


def test_measure_accumulates_errors_and_does_not_hide_them():
    module = load_script()
    server, origin = serve(JsonHandler)
    try:
        measured = module.measure(origin, ["/ok"], runs=1)
    finally:
        server.shutdown()
        server.server_close()
    assert measured["errors"] == 0
    assert measured["endpoints"]["/ok"]["responses"] == 1
    assert measured["endpoints"]["/ok"]["median_bytes"] == len(JsonHandler.body)


@pytest.mark.parametrize("runs", [0, -1])
def test_measure_rejects_nonpositive_runs(runs):
    module = load_script()
    with pytest.raises(ValueError):
        module.measure("http://127.0.0.1:1", ["/"], runs=runs)
