"""GitHub App webhook for current-head research owner review."""

import base64
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Full, Queue
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .design import DesignError, Tree, json_bytes
from .review import signoff

CHECK = "research-design"
COMMIT = re.compile(r"[a-f0-9]{40}\Z")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")


class GitHub:
    def __init__(self, token):
        self.token = token

    def request(self, path, data=None, method=None):
        req = Request(
            f"https://api.github.com{path}",
            data=json_bytes(data) if data is not None else None,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "spec-workbench",
            },
        )
        with urlopen(req, timeout=20) as response:
            return json.load(response)

    def pages(self, path, **params):
        page = 1
        while True:
            rows = self.request(f"{path}?{urlencode(dict(params, per_page=100, page=page))}")
            if isinstance(rows, dict):
                rows = rows["check_runs"]
            yield from rows
            if len(rows) < 100:
                return
            page += 1


def installation(app_id, private_key, installation_id):
    import jwt

    now = int(time.time())
    token = jwt.encode(
        {"iat": now - 30, "exp": now + 540, "iss": app_id}, private_key, algorithm="RS256"
    )
    response = GitHub(token).request(f"/app/installations/{int(installation_id)}/access_tokens", {})
    return GitHub(response["token"])


def fetch_tree(root, repository, token, base, head, number):
    if not (COMMIT.fullmatch(base) and COMMIT.fullmatch(head)):
        raise DesignError("GitHub returned an invalid revision")
    tree = Tree(root)
    tree.git("init", "--bare", "-q")
    credentials = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {credentials}",
    }
    fetch = subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "fetch",
            "--quiet",
            "--no-tags",
            f"https://github.com/{repository}.git",
            base,
            f"refs/pull/{number}/head:refs/review/head",
        ],
        env=env,
        capture_output=True,
        timeout=120,
        check=False,
    )
    if fetch.returncode:
        raise DesignError("Unable to fetch the PR base and head")
    actual = tree.git("rev-parse", "refs/review/head").decode().strip()
    if actual != head:
        raise DesignError("The PR head changed during evaluation")
    return Tree(root, base), Tree(root, head)


def publish(client, endpoint, head, number, app_id, passed, summary):
    external_id = f"pr-{number}:{head}"
    existing = next(
        (
            item
            for item in client.pages(f"{endpoint}/commits/{head}/check-runs", check_name=CHECK)
            if item.get("external_id") == external_id and str(item["app"]["id"]) == str(app_id)
        ),
        None,
    )
    body = {
        "name": CHECK,
        "status": "completed",
        "conclusion": "success" if passed else "failure",
        "output": {
            "title": "Research design approved" if passed else "Research design needs review",
            "summary": summary[:60000],
        },
    }
    if existing:
        client.request(f"{endpoint}/check-runs/{existing['id']}", body, "PATCH")
    else:
        client.request(
            f"{endpoint}/check-runs", {**body, "head_sha": head, "external_id": external_id}
        )


def evaluate(client, repository, number, app_id):
    endpoint = f"/repos/{repository}"
    pr_path = f"{endpoint}/pulls/{number}"
    pr = client.request(pr_path)
    if pr["state"] != "open":
        return
    head, base = pr["head"]["sha"], pr["base"]["sha"]
    try:
        matching = [
            item
            for item in client.pages(f"{endpoint}/pulls", state="open")
            if item["head"]["sha"] == head
        ]
        if len(matching) != 1:
            raise DesignError("Use a distinct head commit for each open pull request")
        with TemporaryDirectory(prefix="spec-workbench-") as folder:
            authority, after = fetch_tree(
                Path(folder), repository, client.token, base, head, number
            )
            merge_base = authority.git("merge-base", base, head).decode().strip()
            before = Tree(authority.root, merge_base)
            rows = list(client.pages(f"{pr_path}/reviews"))
            result = signoff(
                before, after, author=pr["user"]["login"], reviews=rows, authority=authority
            )
        details = [
            "Include this line in the approval review:",
            "",
            f"`Design-impact: {result['impact']['digest']}`",
            "",
            "### Affected processes",
        ]
        for key, reviewer in result["required"].items():
            reason = result["impact"]["processes"].get(key, result["impact"]["unmapped"])
            details.append(f"- **{key}** · reviewer `{reviewer}` · {', '.join(reason)}")
        if not result["required"]:
            details.append("No affected research process.")
        details.extend(["", "### Required follow-up"])
        details.extend(f"- {error}" for error in result["errors"])
        if not result["errors"]:
            details.append("All required design reviews are current.")
        passed, summary = result["passed"], "\n".join(details)
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
        passed, summary = False, f"Design evaluation failed.\n\n```text\n{str(exc)[:4000]}\n```"
    current = client.request(pr_path)
    if current["state"] == "open" and (current["head"]["sha"], current["base"]["sha"]) == (
        head,
        base,
    ):
        publish(client, endpoint, head, number, app_id, passed, summary)


def webhook(app_id, private_key, secret, repositories, host, port):
    events = Queue(maxsize=256)

    def process():
        while True:
            event, payload, repository = events.get()
            try:
                client = installation(app_id, private_key, payload["installation"]["id"])
                if event == "push":
                    ref = payload["ref"]
                    if ref.startswith("refs/heads/"):
                        for pr in client.pages(
                            f"/repos/{repository}/pulls",
                            state="open",
                            base=ref.removeprefix("refs/heads/"),
                        ):
                            evaluate(client, repository, pr["number"], app_id)
                else:
                    evaluate(client, repository, payload["pull_request"]["number"], app_id)
            except Exception as exc:
                print(
                    f"Webhook evaluation failed for {repository}: {type(exc).__name__}",
                    file=sys.stderr,
                )
            finally:
                events.task_done()

    Thread(target=process, name="review-queue", daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def result(self, status):
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self):
            if self.path != "/github/webhook":
                self.result(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2_000_000:
                    self.result(413)
                    return
                body = self.rfile.read(length)
                expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
                if not hmac.compare_digest(self.headers.get("X-Hub-Signature-256", ""), expected):
                    self.result(401)
                    return
                event = self.headers.get("X-GitHub-Event")
                if event == "ping":
                    self.result(204)
                    return
                if event not in {"pull_request", "pull_request_review", "push"}:
                    self.result(204)
                    return
                payload = json.loads(body)
                repository = payload["repository"]["full_name"]
                if repository not in repositories or not REPOSITORY.fullmatch(repository):
                    self.result(403)
                    return
                if event == "pull_request" and payload["action"] not in {
                    "opened",
                    "reopened",
                    "synchronize",
                    "edited",
                    "ready_for_review",
                    "closed",
                }:
                    self.result(204)
                    return
                events.put_nowait((event, payload, repository))
                self.result(202)
            except Full:
                self.result(503)
            except Exception as exc:
                print(f"Webhook processing failed: {type(exc).__name__}", file=sys.stderr)
                self.result(502)

    return ThreadingHTTPServer((host, port), Handler)


def main():
    app_id = os.environ["GITHUB_APP_ID"]
    key = Path(os.environ["GITHUB_APP_PRIVATE_KEY_FILE"]).read_text()
    secret_file = os.environ.get("GITHUB_WEBHOOK_SECRET_FILE")
    secret = (
        Path(secret_file).read_bytes().rstrip(b"\r\n")
        if secret_file
        else (os.environ["GITHUB_WEBHOOK_SECRET"].encode())
    )
    repositories = {name.strip() for name in os.environ["SPEC_GITHUB_REPOSITORIES"].split(",")}
    if not app_id.isdecimal() or not secret or not all(map(REPOSITORY.fullmatch, repositories)):
        raise ValueError(
            "Configure a GitHub App ID, webhook secret, and owner/repository allowlist"
        )
    with webhook(
        app_id,
        key,
        secret,
        repositories,
        os.environ.get("SPEC_GITHUB_BIND", "127.0.0.1"),
        int(os.environ.get("PORT", "8791")),
    ) as server:
        server.serve_forever()
