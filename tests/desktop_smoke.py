"""Launch the packaged Linux app under Xvfb and verify lifecycle and HTTP."""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from spec_workbench import design, scaffold

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_APP = ROOT / "desktop/src-tauri/target/release/bundle/appimage"


def _repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    tree = design.Tree(root)
    tree.git("init", "-b", "main")
    tree.git("config", "user.email", "smoke@example.invalid")
    tree.git("config", "user.name", "Smoke Test")
    scaffold.init(tree, "owner", "backup")
    tree.git("add", "-A")
    tree.git("commit", "-m", "Smoke baseline")
    return root


def _find_log(base: Path) -> Path | None:
    matches = list(base.rglob("sidecar.log"))
    return matches[0] if matches else None


def _wait_log(log: Path, predicate, timeout: float = 20) -> str:
    deadline = time.monotonic() + timeout
    text = ""
    while time.monotonic() < deadline:
        if log.exists():
            text = log.read_text(errors="replace")
            if predicate(text):
                return text
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for sidecar log; last text: {text[-1000:]}")


def verify(app: Path | None = None) -> None:
    if app is None:
        candidates = sorted(DEFAULT_APP.glob("*.AppImage"))
        assert candidates, f"No AppImage found in {DEFAULT_APP}"
        app = candidates[0]
    with tempfile.TemporaryDirectory(prefix="spec-workbench-smoke-") as folder:
        root = Path(folder)
        repo = _repo(root / "study")
        config_home = root / "config"
        data_home = root / "data"
        env = os.environ | {
            "XDG_CONFIG_HOME": str(config_home),
            "XDG_DATA_HOME": str(data_home),
            "XDG_CACHE_HOME": str(root / "cache"),
            "APPIMAGE_EXTRACT_AND_RUN": "1",
        }
        process = subprocess.Popen(
            ["xvfb-run", "-a", str(app), str(repo)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        sidecar_pid = None
        try:
            deadline = time.monotonic() + 25
            log = None
            while time.monotonic() < deadline:
                log = _find_log(data_home)
                if log:
                    break
                time.sleep(0.1)
            assert log is not None, "sidecar log was not created"
            _wait_log(log, lambda text: "ready pid=" in text)
            text = _wait_log(log, lambda value: "GET /api/session 200" in value)
            match = re.search(r"ready pid=(\d+) url=(http://127\.0\.0\.1:\d+)", text)
            assert match, text[-1000:]
            sidecar_pid = int(match.group(1))
            origin = match.group(2)
            session = json.load(urlopen(origin + "/api/session", timeout=5))
            parsed = origin.removeprefix("http://").split(":")
            connection = http.client.HTTPConnection(parsed[0], int(parsed[1]), timeout=5)
            payload = json.dumps(
                {"mermaid": "flowchart TD\n  input --> modeling\n", "expected": None}
            ).encode()
            connection.request(
                "POST",
                "/api/pipeline/export",
                body=payload,
                headers={
                    "Origin": origin,
                    "Content-Type": "application/json",
                    "X-Workbench-Token": session["token"],
                },
            )
            response = connection.getresponse()
            body = json.loads(response.read())
            connection.close()
            assert response.status == 200 and body.get("hash"), body
        finally:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
        if sidecar_pid:
            deadline = time.monotonic() + 8
            alive = True
            while time.monotonic() < deadline:
                try:
                    os.kill(sidecar_pid, 0)
                except ProcessLookupError:
                    alive = False
                    break
                time.sleep(0.1)
            assert not alive, f"sidecar {sidecar_pid} survived app shutdown"


if __name__ == "__main__":
    verify()
