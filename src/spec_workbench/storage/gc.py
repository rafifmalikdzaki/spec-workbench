"""Garbage collection for the content-addressed object store.

Objects are written before the catalog commit that references them, so a
crash between the two leaves an orphan object rather than a dangling row.
Those crash orphans are what this collector reclaims. It enumerates the
store, not the catalog ``objects`` table, because a crash orphan was never
registered in the catalog at all.

A digest is referenced when any catalog row names it: ``snapshots.digest``,
``snapshot_parts.object``, ``refs.snapshot``, or ``changes.object``. That is
the union ``Catalog.unreferenced_objects`` already uses, plus ``refs``,
stated explicitly even though enforced foreign keys make a ref point at a
snapshot row.

Safety: the referenced set is read before anything is enumerated or
deleted, and the full classification finishes before the first delete. If
the catalog cannot be opened or read, the run raises and deletes nothing.

Limitation: a digest that becomes referenced between enumeration and
delete is protected only by the grace period. This module invents no
locking against concurrent writers, so an object newly referenced within
its grace window can still be collected after the window passes. Operators
should run collection when writers are quiescent or keep the grace period
long enough to cover the longest commit in flight.

Grace semantics: an orphan whose age is less than or equal to
``grace_seconds`` is kept and reported in ``kept_recent``; only an age
strictly greater than the grace period is a deletion candidate. An orphan
with unknown age (the store has no ``modified_at``, or it returns None)
counts as fresh and is kept, unless ``grace_seconds`` is 0, in which case
it is a candidate. In a dry run nothing is deleted and ``deleted`` lists
the candidates that a real run would delete.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .catalog import Catalog
from .object_store import FilesystemObjectStore, ObjectStore

__all__ = ["GcReport", "collect", "collect_from", "referenced_digests"]


@dataclass
class GcReport:
    """Outcome of one collection run.

    ``examined`` counts the digests enumerated from the store and
    ``referenced`` counts how many of those the catalog referenced.
    In a dry run, ``deleted`` lists candidates rather than removals.
    """

    examined: int = 0
    referenced: int = 0
    deleted: list[str] = field(default_factory=list)
    kept_recent: list[str] = field(default_factory=list)
    kept_no_delete: list[str] = field(default_factory=list)
    dry_run: bool = False


def referenced_digests(catalog: Catalog) -> set[str]:
    """Return every digest any catalog row names.

    Mirrors the union in ``Catalog.unreferenced_objects`` and adds
    ``refs.snapshot`` so the root set is stated in one place.
    """
    with catalog.read() as db:
        rows = db.execute(
            "SELECT digest FROM snapshots"
            " UNION SELECT object FROM snapshot_parts"
            " UNION SELECT snapshot FROM refs"
            " UNION SELECT object FROM changes"
        )
        return {row[0] for row in rows if row[0] is not None}


def collect_from(
    objects: ObjectStore,
    catalog: Catalog,
    *,
    dry_run: bool = False,
    grace_seconds: float = 3600,
    now: datetime | None = None,
) -> GcReport:
    """Sweep unreferenced objects older than the grace period.

    Unknown-age orphans are kept unless ``grace_seconds`` is 0. Orphans
    older than the grace period go to ``kept_no_delete`` when the store
    has no callable ``delete``. Errors from the catalog read, age lookup,
    or a delete propagate; classification completes before any delete.
    """
    if grace_seconds < 0:
        raise ValueError("grace_seconds must not be negative")
    referenced = referenced_digests(catalog)
    moment = _aware(now) if now is not None else datetime.now(UTC)
    modified_at = getattr(objects, "modified_at", None)
    has_modified_at = callable(modified_at)
    delete = getattr(objects, "delete", None)
    can_delete = callable(delete)

    report = GcReport(dry_run=dry_run)
    candidates: list[str] = []
    for digest in sorted(set(objects.iter_digests())):
        report.examined += 1
        if digest in referenced:
            report.referenced += 1
            continue
        modified = modified_at(digest) if has_modified_at else None
        if modified is None:
            is_recent = grace_seconds > 0
        else:
            age_seconds = (moment - _aware(modified)).total_seconds()
            is_recent = age_seconds <= grace_seconds
        if is_recent:
            report.kept_recent.append(digest)
        elif can_delete:
            candidates.append(digest)
        else:
            report.kept_no_delete.append(digest)

    if dry_run:
        report.deleted = list(candidates)
    else:
        for digest in candidates:
            if delete(digest) is not False:
                report.deleted.append(digest)
    report.deleted.sort()
    report.kept_recent.sort()
    report.kept_no_delete.sort()
    return report


def collect(
    store_directory: str | Path,
    *,
    dry_run: bool = False,
    grace_seconds: float = 3600,
) -> GcReport:
    """Collect from a store directory laid out as WorkspaceService opens it."""
    directory = Path(store_directory)
    objects = FilesystemObjectStore(directory)
    catalog = Catalog(directory / "catalog.sqlite3")
    return collect_from(objects, catalog, dry_run=dry_run, grace_seconds=grace_seconds)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
