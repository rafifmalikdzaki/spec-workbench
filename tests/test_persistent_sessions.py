import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from spec_workbench import design
from spec_workbench.board_auth import server_secret
from spec_workbench.server import make_server


@contextmanager
def background(server):
    with server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def _server(tmp_path, database):
    return make_server(
        None, 0, Path(tmp_path), root=tmp_path, database=database, identity="browser-actor"
    )


def _session(origin):
    with urlopen(origin + "/api/session", timeout=4) as result:
        return json.load(result)


def _post_board(origin, token):
    req = Request(
        origin + "/api/boards",
        headers={
            "Origin": origin,
            "X-Workbench-Token": token,
            "Content-Type": "application/json",
        },
        data=design.json_bytes({"title": "Restart board"}),
    )
    with urlopen(req, timeout=4) as result:
        return json.load(result)


def test_token_survives_server_rebuild_against_same_database(tmp_path):
    database = tmp_path / "boards.sqlite3"
    with background(_server(tmp_path, database)) as origin:
        first = _session(origin)
    with background(_server(tmp_path, database)) as origin:
        second = _session(origin)
        assert second["token"] == first["token"]
        board = _post_board(origin, first["token"])
    assert board["title"] == "Restart board"


def test_token_from_one_database_is_rejected_by_another(tmp_path):
    first_database = tmp_path / "first.sqlite3"
    second_database = tmp_path / "second.sqlite3"
    with background(_server(tmp_path, first_database)) as origin:
        foreign_token = _session(origin)["token"]
    with background(_server(tmp_path, second_database)) as origin:
        assert _session(origin)["token"] != foreign_token
        with pytest.raises(HTTPError) as error:
            _post_board(origin, foreign_token)
    assert error.value.code == 403


def test_secret_is_created_once_and_stable_across_rebuilds(tmp_path):
    database = tmp_path / "boards.sqlite3"
    first = server_secret(database)
    assert len(first) == 32
    assert server_secret(database) == first
    with sqlite3.connect(database) as connection:
        rows = connection.execute("SELECT secret FROM server_secrets").fetchall()
    assert rows == [(first,)]


def test_concurrent_first_creation_converges_on_one_secret(tmp_path):
    database = tmp_path / "boards.sqlite3"
    barrier = threading.Barrier(8)
    results = []
    errors = []

    def create():
        try:
            barrier.wait(timeout=10)
            results.append(server_secret(database))
        except Exception as error:
            errors.append(error)

    workers = [threading.Thread(target=create) for _ in range(8)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=15)
    assert errors == []
    assert len(results) == 8
    assert len(set(results)) == 1
    assert server_secret(database) == results[0]


def test_tampered_token_is_rejected(tmp_path):
    database = tmp_path / "boards.sqlite3"
    with background(_server(tmp_path, database)) as origin:
        token = _session(origin)["token"]
        tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
        with pytest.raises(HTTPError) as error:
            _post_board(origin, tampered)
    assert error.value.code == 403


def test_ephemeral_secret_when_database_is_in_memory_or_unwritable(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    for database in (":memory:", blocker / "boards.sqlite3"):
        secret = server_secret(database)
        assert isinstance(secret, bytes)
        assert len(secret) == 32
