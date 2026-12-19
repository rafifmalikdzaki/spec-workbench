import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from urllib.request import urlopen


def test_ready_json_is_machine_readable_and_serves_session(tmp_path):
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index.html").write_text("<html>ready</html>")
    root = tmp_path / "workspace"
    root.mkdir()
    env = os.environ | {"SPEC_WEB_ASSETS": str(assets)}
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "spec_workbench",
            "--root",
            str(root),
            "serve",
            "--port",
            "0",
            "--ready-json",
            "--bind",
            "127.0.0.1",
        ],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    lines = []
    reader = threading.Thread(target=lambda: lines.append(process.stdout.readline()), daemon=True)
    reader.start()
    try:
        reader.join(timeout=15)
        assert lines, process.stderr.read() if process.poll() is not None else "no ready line"
        ready = json.loads(lines[0])
        assert ready["schema"] == 1
        assert ready["url"].startswith("http://127.0.0.1:")
        with urlopen(ready["url"] + "/api/session", timeout=5) as response:
            session = json.load(response)
        assert session["token"]
        assert session["board_mode"] == "local"
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
