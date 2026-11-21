import hashlib
import hmac
import json
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from spec_workbench import github_app


def test_github_webhook_checks_signature_and_queues_review(monkeypatch):
    received = []
    done = Event()
    client = object()

    def evaluate(actual, repo, pr, app):
        received.append((actual, repo, pr, app))
        done.set()

    monkeypatch.setattr(github_app, "installation", lambda *_: client)
    monkeypatch.setattr(github_app, "evaluate", evaluate)
    with github_app.webhook("1", "test", b"secret", {"org/lab"}, "127.0.0.1", 0) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/github/webhook"
            body = json.dumps(
                {
                    "installation": {"id": 1},
                    "repository": {"full_name": "org/lab"},
                    "pull_request": {"number": 8},
                }
            ).encode()
            headers = {"X-GitHub-Event": "pull_request_review"}
            with pytest.raises(HTTPError) as error:
                urlopen(Request(url, data=body, headers=headers), timeout=2)
            assert error.value.code == 401
            assert received == []
            signature = hmac.new(b"secret", body, hashlib.sha256).hexdigest()
            headers["X-Hub-Signature-256"] = f"sha256={signature}"
            with urlopen(Request(url, data=body, headers=headers), timeout=2) as response:
                assert response.status == 202
            assert done.wait(2)
            assert received == [(client, "org/lab", 8, "1")]
        finally:
            server.shutdown()
            worker.join()


def test_check_run_reuses_its_existing_record():
    sha = "b" * 40
    calls = []

    class Client:
        def pages(self, *_args, **_params):
            yield {"external_id": f"pr-8:{sha}", "id": 7, "app": {"id": 42}}

        def request(self, path, body, method=None):
            calls.append((path, body, method))

    github_app.publish(Client(), "/repos/org/lab", sha, 8, "42", False, "Waiting for owner")
    assert len(calls) == 1
    path, body, method = calls[0]
    assert path == "/repos/org/lab/check-runs/7"
    assert method == "PATCH"
    assert body["conclusion"] == "failure"
