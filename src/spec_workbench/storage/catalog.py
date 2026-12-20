"""Transactional SQLite index over the content-addressed object store.

The catalog is the only owner of refs and the only place that answers queries;
the object store stays immutable and is never queried. Objects are written
before a catalog commit, so a crash between the two leaves an orphan object
rather than a dangling row, and the ``objects`` table plus the reference tables
are what a later collector sweeps.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path

from ..identifiers import is_identifier

SCHEMA_VERSION = 3
DEFAULT_BRANCH = "main"
CURRENT_BRANCH_CURSOR = "branch/current"

_V1 = (
    """
    CREATE TABLE objects (
        digest TEXT PRIMARY KEY,
        size INTEGER NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE snapshots (
        digest TEXT PRIMARY KEY REFERENCES objects(digest),
        kind TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE snapshot_parts (
        snapshot TEXT NOT NULL REFERENCES snapshots(digest),
        name TEXT NOT NULL,
        object TEXT NOT NULL REFERENCES objects(digest),
        PRIMARY KEY (snapshot, name)
    )
    """,
    "CREATE INDEX snapshot_parts_object ON snapshot_parts (object)",
    """
    CREATE TABLE refs (
        name TEXT PRIMARY KEY,
        snapshot TEXT NOT NULL REFERENCES snapshots(digest),
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE receipts (
        scope TEXT NOT NULL,
        scope_id TEXT NOT NULL,
        op_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        result TEXT,
        created_at TEXT NOT NULL,
        PRIMARY KEY (scope, scope_id, op_id)
    )
    """,
    """
    CREATE TABLE changes (
        board_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        op_id TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        target TEXT NOT NULL,
        object TEXT NOT NULL REFERENCES objects(digest),
        PRIMARY KEY (board_id, revision),
        UNIQUE (board_id, op_id)
    )
    """,
    """
    CREATE TABLE sync_cursors (
        name TEXT PRIMARY KEY,
        cursor TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)

_V2 = (
    """
    CREATE TABLE changes_v2 (
        board_id TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT 'main',
        revision INTEGER NOT NULL,
        op_id TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        target TEXT NOT NULL,
        object TEXT NOT NULL REFERENCES objects(digest),
        PRIMARY KEY (board_id, branch, revision),
        UNIQUE (board_id, op_id)
    )
    """,
    """
    INSERT INTO changes_v2 (board_id, branch, revision, op_id, actor, created_at, target, object)
    SELECT board_id, 'main', revision, op_id, actor, created_at, target, object FROM changes
    """,
    "DROP TABLE changes",
    "ALTER TABLE changes_v2 RENAME TO changes",
)

_V3_CREATE = """
    CREATE TABLE changes_v3 (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        board_id TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT 'main',
        revision INTEGER NOT NULL,
        op_id TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        target TEXT NOT NULL,
        object TEXT NOT NULL REFERENCES objects(digest),
        UNIQUE (board_id, op_id)
    )
    """

_V3_FINAL = """
    CREATE TABLE changes (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        board_id TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT 'main',
        revision INTEGER NOT NULL,
        op_id TEXT NOT NULL,
        actor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        target TEXT NOT NULL,
        object TEXT NOT NULL REFERENCES objects(digest),
        UNIQUE (board_id, op_id)
    )
    """

_MIGRATIONS: tuple[tuple[int, Sequence[str]], ...] = ((1, _V1), (2, _V2), (3, ()))


def _apply_v3(db: sqlite3.Connection) -> None:
    columns = {row[1] for row in db.execute("PRAGMA table_info(changes)")}
    if not columns:
        db.execute(_V3_FINAL)
        return
    branch_expr = "branch" if "branch" in columns else "'main'"
    db.execute(_V3_CREATE)
    db.execute(
        "INSERT INTO changes_v3"
        " (board_id, branch, revision, op_id, actor, created_at, target, object)"
        f" SELECT board_id, {branch_expr}, revision, op_id, actor, created_at, target, object"
        " FROM changes ORDER BY rowid"
    )
    db.execute("DROP TABLE changes")
    db.execute("ALTER TABLE changes_v3 RENAME TO changes")


class CatalogError(Exception):
    """A catalog operation failed."""


class CatalogVersionError(CatalogError):
    """The database was written by a newer catalog than this code."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Catalog:
    """Schema-versioned index. Every method takes the connection it runs on.

    Callers open ``transaction()`` for writes and ``read()`` for reads, so the
    unit of atomicity is visible at the call site instead of hidden per method.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Run a write transaction that takes the write lock up front."""
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                with suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """Run reads against one stable snapshot of the database."""
        db = self._connect()
        try:
            db.execute("BEGIN")
            try:
                yield db
            finally:
                with suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
        finally:
            db.close()

    def _migrate(self) -> None:
        with self.transaction() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " version INTEGER PRIMARY KEY,"
                " applied_at TEXT NOT NULL)"
            )
            rows = db.execute("SELECT version FROM schema_migrations")
            applied = {row["version"] for row in rows}
            if max(applied, default=0) > SCHEMA_VERSION:
                raise CatalogVersionError(
                    f"Catalog at {self.path} uses schema {max(applied)}, this code knows "
                    f"{SCHEMA_VERSION}"
                )
            baseline = not applied
            highest = max(applied, default=0)
            for version, statements in _MIGRATIONS:
                if version in applied or version < highest:
                    continue
                if version == 3:
                    _apply_v3(db)
                for statement in statements:
                    db.execute(statement)
                if baseline and version != SCHEMA_VERSION:
                    continue
                db.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, _now()),
                )

    def applied_versions(self, db: sqlite3.Connection) -> list[int]:
        rows = db.execute("SELECT version FROM schema_migrations ORDER BY version")
        return [row["version"] for row in rows]

    def record_object(self, db: sqlite3.Connection, digest: str, size: int) -> None:
        db.execute(
            "INSERT OR IGNORE INTO objects (digest, size, created_at) VALUES (?, ?, ?)",
            (digest, size, _now()),
        )

    def record_snapshot(
        self, db: sqlite3.Connection, digest: str, kind: str, parts: Mapping[str, str]
    ) -> None:
        """Index one immutable snapshot and the objects its manifest names.

        Every part digest must already have an ``objects`` row, which is what
        keeps a catalog commit from pointing at bytes that were never stored. A
        savepoint makes the snapshot and its parts land together, so a rejected
        part leaves no half-indexed snapshot behind.
        """
        db.execute("SAVEPOINT record_snapshot")
        try:
            db.execute(
                "INSERT OR IGNORE INTO snapshots (digest, kind, created_at) VALUES (?, ?, ?)",
                (digest, kind, _now()),
            )
            db.executemany(
                "INSERT OR IGNORE INTO snapshot_parts (snapshot, name, object) VALUES (?, ?, ?)",
                [(digest, name, object_digest) for name, object_digest in parts.items()],
            )
        except sqlite3.Error:
            db.execute("ROLLBACK TO record_snapshot")
            db.execute("RELEASE record_snapshot")
            raise
        db.execute("RELEASE record_snapshot")

    def snapshot_parts(self, db: sqlite3.Connection, snapshot: str) -> dict[str, str]:
        rows = db.execute(
            "SELECT name, object FROM snapshot_parts WHERE snapshot = ? ORDER BY name", (snapshot,)
        )
        return {row["name"]: row["object"] for row in rows}

    def snapshot_kind(self, db: sqlite3.Connection, snapshot: str) -> str | None:
        row = db.execute("SELECT kind FROM snapshots WHERE digest = ?", (snapshot,)).fetchone()
        return None if row is None else row["kind"]

    def set_ref(self, db: sqlite3.Connection, name: str, snapshot: str) -> None:
        db.execute(
            "INSERT INTO refs (name, snapshot, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT (name) DO UPDATE SET snapshot = excluded.snapshot,"
            " updated_at = excluded.updated_at",
            (name, snapshot, _now()),
        )

    def ref(self, db: sqlite3.Connection, name: str) -> str | None:
        row = db.execute("SELECT snapshot FROM refs WHERE name = ?", (name,)).fetchone()
        return None if row is None else row["snapshot"]

    def list_refs(self, db: sqlite3.Connection, prefix: str = "") -> dict[str, str]:
        rows = db.execute(
            "SELECT name, snapshot FROM refs WHERE name LIKE ? ESCAPE '\\' ORDER BY name",
            (_like(prefix),),
        )
        return {row["name"]: row["snapshot"] for row in rows}

    def record_receipt(
        self,
        db: sqlite3.Connection,
        scope: str,
        scope_id: str,
        op_id: str,
        fingerprint: str,
        result: str | None = None,
    ) -> None:
        """Record one idempotency receipt. A reused op_id with another fingerprint raises."""
        db.execute(
            "INSERT INTO receipts (scope, scope_id, op_id, fingerprint, result, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (scope, scope_id, op_id, fingerprint, result, _now()),
        )

    def receipt(self, db: sqlite3.Connection, scope: str, scope_id: str, op_id: str):
        return db.execute(
            "SELECT fingerprint, result FROM receipts WHERE scope = ? AND scope_id = ?"
            " AND op_id = ?",
            (scope, scope_id, op_id),
        ).fetchone()

    def receipts(self, db: sqlite3.Connection, scope: str) -> list[sqlite3.Row]:
        return db.execute(
            "SELECT scope_id, op_id, fingerprint, result FROM receipts WHERE scope = ?"
            " ORDER BY scope_id, op_id",
            (scope,),
        ).fetchall()

    def record_change(
        self,
        db: sqlite3.Connection,
        board_id: str,
        revision: int,
        op_id: str,
        actor: str,
        created_at: str,
        target: str,
        object_digest: str,
        branch: str = DEFAULT_BRANCH,
    ) -> int:
        cursor = db.execute(
            "INSERT INTO changes"
            " (board_id, branch, revision, op_id, actor, created_at, target, object)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (board_id, branch, revision, op_id, actor, created_at, target, object_digest),
        )
        return int(cursor.lastrowid)

    def changes(
        self,
        db: sqlite3.Connection,
        board_id: str,
        since: int = 0,
        branch: str | None = None,
    ) -> list[sqlite3.Row]:
        if branch is None:
            branch = self.current_branch(db)
        return db.execute(
            "SELECT seq, board_id, branch, revision, op_id, actor, created_at, target, object"
            " FROM changes WHERE board_id = ? AND branch = ? AND revision > ? ORDER BY seq",
            (board_id, branch, since),
        ).fetchall()

    def set_cursor(self, db: sqlite3.Connection, name: str, cursor: str) -> None:
        db.execute(
            "INSERT INTO sync_cursors (name, cursor, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT (name) DO UPDATE SET cursor = excluded.cursor,"
            " updated_at = excluded.updated_at",
            (name, cursor, _now()),
        )

    def cursor(self, db: sqlite3.Connection, name: str) -> str | None:
        row = db.execute("SELECT cursor FROM sync_cursors WHERE name = ?", (name,)).fetchone()
        return None if row is None else row["cursor"]

    def current_branch(self, db: sqlite3.Connection) -> str:
        name = self.cursor(db, CURRENT_BRANCH_CURSOR)
        if (
            isinstance(name, str)
            and bool(name)
            and not name.startswith(".")
            and "/" not in name
            and "\\" not in name
            and is_identifier(name)
        ):
            return name
        return DEFAULT_BRANCH

    def unreferenced_objects(self, db: sqlite3.Connection) -> list[str]:
        """Digests a collector may drop: registered, but no snapshot, part or change names them."""
        rows = db.execute(
            "SELECT digest FROM objects WHERE digest NOT IN ("
            " SELECT digest FROM snapshots"
            " UNION SELECT object FROM snapshot_parts"
            " UNION SELECT object FROM changes"
            ") ORDER BY digest"
        )
        return [row["digest"] for row in rows]


def _like(prefix: str) -> str:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"
