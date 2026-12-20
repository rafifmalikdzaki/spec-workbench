"""Identity for local work and a trusted shared-board proxy."""

import getpass
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .board_workspace import ID, WorkspaceError

ROLES = {"admin", "editor", "member"}


def _os_user():
    try:
        return getpass.getuser()
    except KeyError:
        return str(os.getuid())


def local_actor(identity=None):
    name = identity or os.environ.get("SPEC_BOARD_ACTOR") or _os_user()
    if not ID.fullmatch(name):
        raise WorkspaceError("Local identity must use letters, numbers, dots, @, _ or -")
    return {"id": name, "role": "admin", "verified": False}


@dataclass(frozen=True)
class SharedAccess:
    origin: str
    members: dict
    proxy_key: str

    @classmethod
    def open(cls, origin, member_file):
        parts = urlsplit(origin)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.path
            or parts.query
            or parts.fragment
            or parts.username
        ):
            raise WorkspaceError("Shared hosting requires an HTTPS origin without a path")
        key_file = os.environ.get("SPEC_BOARD_PROXY_KEY_FILE")
        key = (
            Path(key_file).read_text().strip()
            if key_file
            else os.environ.get("SPEC_BOARD_PROXY_KEY", "")
        )
        if len(key) < 32:
            raise WorkspaceError("Configure a board proxy key of at least 32 characters")
        members = json.loads(member_file.read_bytes())
        if (
            not isinstance(members, dict)
            or not members
            or any(not ID.fullmatch(name) or role not in ROLES for name, role in members.items())
        ):
            raise WorkspaceError(
                "Members must map authenticated usernames to admin, editor or member"
            )
        if "admin" not in members.values():
            raise WorkspaceError("Configure at least one shared-workspace administrator")
        return cls(origin, members, key)

    @property
    def host(self):
        return urlsplit(self.origin).netloc

    def actor(self, headers):
        credential = headers.get("X-Workbench-Proxy-Key", "")
        if not hmac.compare_digest(credential.encode(), self.proxy_key.encode()):
            raise PermissionError("Connect through the authenticated team proxy")
        name = headers.get("X-Workbench-User", "")
        role = self.members.get(name)
        if role is None:
            raise PermissionError("This account is outside the board workspace")
        return {"id": name, "role": role, "verified": True}


def session_token(secret, actor):
    return hmac.new(secret, actor["id"].encode(), hashlib.sha256).hexdigest()


def _ephemeral_secret():
    return secrets.token_bytes(32)


def _stored_server_secret(database):
    row = None
    try:
        database = Path(database)
        database.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(database, timeout=30, isolation_level=None)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    "CREATE TABLE IF NOT EXISTS server_secrets "
                    "(id INTEGER PRIMARY KEY CHECK (id = 1), secret BLOB NOT NULL)"
                )
                row = connection.execute(
                    "SELECT secret FROM server_secrets WHERE id = 1"
                ).fetchone()
                if row is None:
                    connection.execute(
                        "INSERT OR IGNORE INTO server_secrets (id, secret) VALUES (1, ?)",
                        (secrets.token_bytes(32),),
                    )
                    row = connection.execute(
                        "SELECT secret FROM server_secrets WHERE id = 1"
                    ).fetchone()
                connection.execute("COMMIT")
            except BaseException:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
    except (OSError, sqlite3.Error):
        return None
    secret = row[0] if row else None
    if not isinstance(secret, (bytes, bytearray, memoryview)) or len(secret) != 32:
        return None
    return bytes(secret)


def server_secret(database):
    if database is None or str(database) == ":memory:":
        return _ephemeral_secret()
    stored = _stored_server_secret(database)
    return stored if stored is not None else _ephemeral_secret()
