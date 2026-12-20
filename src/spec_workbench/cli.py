"""CLI for design work, incremental checks, and review."""

import argparse
import json
import sqlite3
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import (
    __version__,
    board_cli,
    cli_format,
    config,
    design,
    evidence,
    manifest_edit,
    migration,
    opener,
    pipeline,
    repro,
    review,
    scaffold,
)
from .storage.catalog import Catalog, CatalogError
from .storage.gc import collect as collect_garbage
from .storage.object_store import FilesystemObjectStore, ObjectStoreError
from .storage.scene_store import SceneError, SceneStore
from .sync import SyncError, sync_stores
from .versioning import MergeConflict, MergeError, StoreVersioning, VersioningError

_NON_TTY_JSON_COMMANDS = {
    "board",
    "review",
    "inventory",
    "context",
    "agent-start",
    "handoff",
    "init",
    "trace",
    "disposition",
    "checkpoint",
    "store",
}


def _common_flags():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    common.add_argument("--human", action="store_true", default=argparse.SUPPRESS)
    common.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS)
    return common


def parser():
    common = _common_flags()
    cli = argparse.ArgumentParser(prog="spec", description=__doc__)
    cli.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    cli.add_argument("--root", default=".", help="Study repository")
    cli.add_argument("--json", action="store_true", default=False)
    cli.add_argument("--human", action="store_true", default=False)
    cli.add_argument("--no-color", action="store_true", default=False)
    sub = cli.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", parents=[common])
    init.add_argument("--owner", required=True)
    init.add_argument("--backup", required=True)
    sub.add_parser("lock", parents=[common])
    sub.add_parser("inventory", parents=[common])

    for cmd in (
        "status",
        "diff",
        "stack",
        "context",
        "agent-start",
        "propose",
        "disposition",
        "handoff",
    ):
        action = sub.add_parser(cmd, parents=[common])
        action.add_argument("--from", dest="base", required=cmd == "handoff")
        action.add_argument("--to", dest="head", required=cmd == "handoff")
        if cmd == "status":
            action.add_argument("--lock", action="store_true")
            action.add_argument("--exit-code", action="store_true")
        if cmd == "propose":
            action.add_argument("file", type=Path)
        if cmd == "disposition":
            action.add_argument("process")
            action.add_argument("reason")
        if cmd == "diff":
            action.add_argument("--artifact")
            action.add_argument("--stat", action="store_true")
            action.add_argument("--exit-code", action="store_true")

    blame = sub.add_parser("blame", parents=[common])
    blame.add_argument("artifact")
    blame.add_argument("--at", default="HEAD")

    show = sub.add_parser("show", parents=[common])
    show.add_argument("artifact")
    show.add_argument("--at")
    show.add_argument("--open", action="store_true")

    open_cmd = sub.add_parser("open", parents=[common])
    open_cmd.add_argument("target")
    open_cmd.add_argument("--wait", action="store_true")
    open_cmd.add_argument("--export", action="store_true")

    dag_cmd = sub.add_parser("dag", parents=[common])
    dag_cmd.add_argument("targets", nargs="*")
    dag_cmd.add_argument("--from", dest="base")
    dag_cmd.add_argument("--format", choices=("ascii", "mermaid", "dot"), default="ascii")
    dag_cmd.add_argument("--upstream", action="store_true")
    dag_cmd.add_argument("--downstream", action="store_true")
    dag_cmd.add_argument("--only-affected", action="store_true")
    dag_cmd.add_argument("--export", action="store_true")
    dag_cmd.add_argument("--open", action="store_true")
    dag_cmd.add_argument("--force", action="store_true")

    repro_cmd = sub.add_parser("repro", aliases=("check",), parents=[common])
    repro_cmd.add_argument("processes", nargs="*")
    repro_cmd.add_argument("--dry-run", action="store_true")
    repro_cmd.add_argument("--force", action="store_true")
    repro_cmd.add_argument("--single-item", action="store_true")
    repro_cmd.add_argument("--downstream", action="store_true")
    repro_cmd.add_argument("--keep-going", action="store_true")
    repro_cmd.add_argument("--no-trace", action="store_true")

    edit = sub.add_parser("edit", parents=[common])
    edit.add_argument("artifact")
    edit.add_argument("--stdin", action="store_true")

    log_cmd = sub.add_parser("log", parents=[common])
    log_cmd.add_argument("--limit", type=int, default=10)

    cfg = sub.add_parser("config", parents=[common])
    cfg_sub = cfg.add_subparsers(dest="config_command", required=True)
    cfg_list = cfg_sub.add_parser("list", parents=[common])
    cfg_list.add_argument("--global", dest="global_scope", action="store_true")
    cfg_get = cfg_sub.add_parser("get", parents=[common])
    cfg_get.add_argument("key")
    cfg_set = cfg_sub.add_parser("set", parents=[common])
    cfg_set.add_argument("key")
    cfg_set.add_argument("value")
    cfg_set.add_argument("--global", dest="global_scope", action="store_true")
    cfg_unset = cfg_sub.add_parser("unset", parents=[common])
    cfg_unset.add_argument("key")
    cfg_unset.add_argument("--global", dest="global_scope", action="store_true")

    sub.add_parser("doctor", parents=[common])

    completion = sub.add_parser("completion", parents=[common])
    completion.add_argument("shell", choices=("bash", "zsh", "fish"))

    checkpoint = sub.add_parser("checkpoint", parents=[common])
    actions = checkpoint.add_subparsers(dest="checkpoint_command", required=True)
    actions.add_parser("list", parents=[common])
    approval = actions.add_parser("approve", parents=[common])
    approval.add_argument("version")
    approval.add_argument("--commit")

    verify_cmd = sub.add_parser("verify", parents=[common])
    verify_cmd.add_argument("--from", dest="base")
    verify_cmd.add_argument("--to", dest="head")
    verify_cmd.add_argument("--run-checks", action="store_true")
    verify_cmd.add_argument("--all-evidence", action="store_true")

    store_cmd = sub.add_parser("store", parents=[common])
    store_sub = store_cmd.add_subparsers(dest="store_command", required=True)
    store_migrate = store_sub.add_parser("migrate", parents=[common])
    store_migrate.add_argument(
        "--from", dest="source", required=True, help="Legacy boards SQLite database"
    )
    store_migrate.add_argument(
        "--to", dest="destination", required=True, help="New store destination directory"
    )
    store_migrate.add_argument(
        "--dry-run",
        action="store_true",
        help="Report the migration plan without writing the destination",
    )
    store_verify = store_sub.add_parser("verify", parents=[common])
    store_verify.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Migrated store directory to verify",
    )
    store_snapshot = store_sub.add_parser("snapshot", parents=[common])
    store_snapshot.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Store directory to snapshot",
    )
    store_snapshot.add_argument(
        "-m", "--message", dest="message", required=True, help="Snapshot message"
    )
    store_snapshot.add_argument("--actor", default="cli", help="Actor recorded on the snapshot")
    store_log = store_sub.add_parser("log", parents=[common])
    store_log.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Store directory to list snapshots from",
    )
    store_log.add_argument("--limit", type=int, help="Maximum snapshots to list, newest first")
    store_show = store_sub.add_parser("show", parents=[common])
    store_show.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Store directory holding the snapshot",
    )
    store_show.add_argument("digest", help="Workspace snapshot digest")
    store_branch = store_sub.add_parser("branch", parents=[common])
    store_branch.add_argument(
        "--to",
        "--store",
        dest="destination",
        default=argparse.SUPPRESS,
        help="Store directory holding the branches",
    )
    branch_sub = store_branch.add_subparsers(dest="store_branch_command", required=True)
    branch_create = branch_sub.add_parser("create", parents=[common])
    branch_create.add_argument(
        "--to",
        "--store",
        dest="destination",
        default=argparse.SUPPRESS,
        help="Store directory holding the branches",
    )
    branch_create.add_argument("name", help="Branch name to create")
    branch_create.add_argument(
        "--from",
        dest="from_snapshot",
        help="Snapshot digest to branch from; defaults to the current branch head",
    )
    branch_list = branch_sub.add_parser("list", parents=[common])
    branch_list.add_argument(
        "--to",
        "--store",
        dest="destination",
        default=argparse.SUPPRESS,
        help="Store directory holding the branches",
    )
    branch_switch = branch_sub.add_parser("switch", parents=[common])
    branch_switch.add_argument(
        "--to",
        "--store",
        dest="destination",
        default=argparse.SUPPRESS,
        help="Store directory holding the branches",
    )
    branch_switch.add_argument("name", help="Branch name to switch to")
    store_restore = store_sub.add_parser("restore", parents=[common])
    store_restore.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Store directory holding the snapshot",
    )
    store_restore.add_argument("digest", help="Workspace snapshot digest to restore from")
    store_restore.add_argument("board_id", help="Board to restore")
    store_merge = store_sub.add_parser("merge", parents=[common])
    store_merge.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Store directory to merge into",
    )
    store_merge.add_argument("branch", help="Branch to merge into the current branch")
    store_merge.add_argument("--actor", default="cli", help="Actor recorded on the merge")
    store_merge.add_argument(
        "-m", "--message", dest="message", default=None, help="Merge snapshot message"
    )
    store_sync = store_sub.add_parser("sync", parents=[common])
    store_sync.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Destination store directory",
    )
    store_sync.add_argument(
        "--from",
        dest="source",
        required=True,
        help="Source store directory to sync from",
    )
    store_gc = store_sub.add_parser("gc", parents=[common])
    store_gc.add_argument(
        "--to",
        "--store",
        dest="destination",
        required=True,
        help="Store directory to collect",
    )
    store_gc.add_argument(
        "--dry-run",
        action="store_true",
        help="Report deletion candidates without deleting",
    )
    store_gc.add_argument(
        "--grace-seconds",
        dest="grace_seconds",
        type=float,
        default=3600,
        help="Keep unreferenced objects younger than this age in seconds",
    )

    stage_cmd = sub.add_parser("stage", parents=[common])
    stage_cmd.add_argument("process")
    stage_cmd.add_argument("--add-code", action="append", default=[])
    stage_cmd.add_argument("--rm-code", action="append", default=[])
    stage_cmd.add_argument("--add-check", action="append", default=[])
    stage_cmd.add_argument("--rm-check", action="append", default=[])
    stage_cmd.add_argument("--add-dep", action="append", default=[])
    stage_cmd.add_argument("--rm-dep", action="append", default=[])
    stage_cmd.add_argument("--add-evidence", action="append", default=[])
    stage_cmd.add_argument("--rm-evidence", action="append", default=[])
    stage_cmd.add_argument("--add-decision", action="append", default=[])
    stage_cmd.add_argument("--rm-decision", action="append", default=[])
    stage_cmd.add_argument("--owner")
    stage_cmd.add_argument("--backup")
    stage_cmd.add_argument("--lock", dest="relock", action="store_true")

    ev_cmd = sub.add_parser("evidence", parents=[common])
    ev_sub = ev_cmd.add_subparsers(dest="evidence_command", required=True)
    for provider in ("mlflow", "wandb", "json"):
        run = ev_sub.add_parser(provider, parents=[common])
        run.add_argument("run_id", help="Provider run ID or JSON file")
        run.add_argument(
            "--class",
            dest="classification",
            required=True,
            choices=("synthetic", "diagnostic", "measured"),
        )
        run.add_argument("--metric", action="append", default=[])
        run.add_argument("--parameter", action="append", default=[])
        run.add_argument("--tracking-uri")
    ev_list = ev_sub.add_parser("list", parents=[common])
    ev_list.add_argument("--provider", choices=("mlflow", "wandb", "json"))
    ev_list.add_argument(
        "--class", dest="classification", choices=("synthetic", "diagnostic", "measured")
    )
    ev_show = ev_sub.add_parser("show", parents=[common])
    ev_show.add_argument("selector")
    ev_diff = ev_sub.add_parser("diff", parents=[common])
    ev_diff.add_argument("left")
    ev_diff.add_argument("right")
    ev_table = ev_sub.add_parser("table", parents=[common])
    ev_table.add_argument("--provider", choices=("mlflow", "wandb", "json"))
    ev_table.add_argument(
        "--class", dest="classification", choices=("synthetic", "diagnostic", "measured")
    )
    ev_table.add_argument("--metric", action="append", default=[])
    ev_table.add_argument("--param", action="append", default=[])
    ev_table.add_argument("--sort-by")
    ev_table.add_argument("--baseline")

    exp_cmd = sub.add_parser("exp", parents=[common])
    exp_sub = exp_cmd.add_subparsers(dest="exp_command", required=True)
    for exp_name in ("show", "table", "list"):
        exp_view = exp_sub.add_parser(exp_name, parents=[common])
        exp_view.add_argument("--provider", choices=("mlflow", "wandb", "json"))
        exp_view.add_argument(
            "--class", dest="classification", choices=("synthetic", "diagnostic", "measured")
        )
        exp_view.add_argument("--metric", action="append", default=[])
        exp_view.add_argument("--param", action="append", default=[])
        exp_view.add_argument("--sort-by")
        exp_view.add_argument("--baseline")
    exp_diff = exp_sub.add_parser("diff", parents=[common])
    exp_diff.add_argument("left")
    exp_diff.add_argument("right")

    trace = sub.add_parser("trace", parents=[common])
    trace.add_argument("trace_args", nargs="*")

    serve = sub.add_parser("serve", parents=[common])
    serve.add_argument("--port", type=int, default=8790)
    serve.add_argument("--bind", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    serve.add_argument(
        "--allow-unauth-bind",
        action="store_true",
        help="Allow non-loopback binding without shared authentication",
    )
    serve.add_argument("--shared-members", type=Path)
    serve.add_argument("--origin", help="HTTPS origin for a shared workspace")
    serve.add_argument(
        "--ready-json",
        action="store_true",
        help="Print one machine-readable JSON line with the bound URL before serving",
    )

    board_cli.add_arguments(cli, sub, common)
    return cli


def _lock_status(tree):
    raw = tree.read(design.LOCK)
    computed = design.snapshot(tree, strict=False)
    if raw is None:
        return {
            "mode": "lock",
            "fresh": False,
            "missing": True,
            "manifest_changed": True,
            "changed_records": sorted(computed["records"]),
            "changed_files": sorted(computed["files"]),
        }
    stored = json.loads(raw)
    old_records = stored.get("records", {})
    new_records = computed["records"]
    changed_records = [
        key
        for key in sorted(old_records.keys() | new_records.keys())
        if old_records.get(key) != new_records.get(key)
    ]
    old_files = stored.get("files", {})
    new_files = computed["files"]
    changed_files = [
        key
        for key in sorted(old_files.keys() | new_files.keys())
        if old_files.get(key) != new_files.get(key)
    ]
    fresh = raw == design.json_bytes(computed)
    return {
        "mode": "lock",
        "fresh": fresh,
        "missing": False,
        "manifest_changed": stored.get("manifest") != computed["manifest"],
        "changed_records": changed_records,
        "changed_files": changed_files,
    }


def _repo_root_or_none(root_arg):
    with suppress(design.DesignError):
        return design.Tree.open(root_arg).root
    return None


def _run_config(args):
    root = _repo_root_or_none(args.root)
    cmd = args.config_command
    if cmd == "list":
        return config.list_entries(root=root, global_scope=args.global_scope)
    if cmd == "get":
        value, source = config.get_value_with_source(args.key, root=root)
        return {"key": args.key, "value": value, "source": source}
    if cmd == "set":
        return config.set_value(args.key, args.value, root=root, global_scope=args.global_scope)
    if cmd == "unset":
        return config.unset_value(args.key, root=root, global_scope=args.global_scope)
    raise design.DesignError(f"Unknown config command: {cmd}")


def _run_doctor(args):
    checks = []
    root = None
    working = None
    try:
        working = design.Tree.open(args.root)
        root = working.root
        try:
            head = design.Tree.open(root, "HEAD").ref
            checks.append({"name": "git", "status": "pass", "detail": f"HEAD {head[:12]}"})
        except design.DesignError:
            checks.append({"name": "git", "status": "warn", "detail": "Repository has no commits"})
    except design.DesignError as exc:
        checks.append({"name": "git", "status": "fail", "detail": str(exc)})

    if working is not None:
        try:
            design.manifest(working)
            checks.append({"name": "manifest", "status": "pass", "detail": design.MANIFEST})
            lock = _lock_status(working)
            if lock["fresh"]:
                checks.append(
                    {"name": "lock", "status": "pass", "detail": "design.lock.json fresh"}
                )
            else:
                checks.append(
                    {
                        "name": "lock",
                        "status": "warn",
                        "detail": "design.lock.json is missing or stale (run: spec lock)",
                    }
                )
        except design.DesignError as exc:
            checks.append({"name": "manifest", "status": "fail", "detail": str(exc)})

        db_path = root / ".spec-workbench" / "boards.sqlite3"
        if db_path.exists():
            checks.append({"name": "board_db", "status": "pass", "detail": str(db_path)})
        else:
            checks.append({"name": "board_db", "status": "pass", "detail": "not initialized yet"})

    display = opener.has_display()
    checks.append(
        {
            "name": "display",
            "status": "pass",
            "detail": "graphical display available" if display else "headless terminal",
        }
    )
    try:
        cmd, mode = opener.detect_editor(mermaid=True, root=root)
        checks.append(
            {"name": "mermaid_editor", "status": "pass", "detail": f"{' '.join(cmd)} ({mode})"}
        )
    except design.DesignError as exc:
        checks.append({"name": "mermaid_editor", "status": "warn", "detail": str(exc)})
    try:
        from . import server

        assets_dir = server.resolve_web_assets()
        checks.append({"name": "web_assets", "status": "pass", "detail": str(assets_dir)})
    except design.DesignError as exc:
        checks.append({"name": "web_assets", "status": "warn", "detail": str(exc)})
    return {"ok": all(item["status"] != "fail" for item in checks), "checks": checks}


def _run_show(working, args):
    target_tree = design.Tree.open(working.root, args.at) if args.at else working
    record = design.artifacts(design.manifest(target_tree)).get(args.artifact)
    if record is None:
        raise design.DesignError(f"Unknown artifact: {args.artifact}")
    raw = target_tree.read(record["path"])
    if raw is None:
        raise design.DesignError(f"The registered source is missing: {record['path']}")
    result = {
        "id": args.artifact,
        "path": record["path"],
        "kind": record["kind"],
        "ref": target_tree.ref,
        "hash": design.sha(raw),
        "source": raw.decode(),
    }
    if args.open:
        if target_tree.ref is None:
            open_target = working.path(record["path"])
        else:
            preview_dir = working.root / ".spec-workbench" / "preview"
            preview_dir.mkdir(parents=True, exist_ok=True)
            open_target = preview_dir / Path(record["path"]).name
            design.atomic_write(open_target, raw)
        result["opened"] = opener.open_path(open_target, root=working.root)
    return result


def _run_open(working, args):
    if args.target == "pipeline":
        if getattr(args, "export", False):
            exported = pipeline.export_pipeline(working)
            target_path = working.path(exported["path"])
        else:
            target_path = pipeline.write_preview(working)
        return opener.open_path(target_path, mermaid=True, root=working.root, wait=args.wait)
    record = design.artifacts(design.manifest(working)).get(args.target)
    if record is None:
        raise design.DesignError(f"Unknown open target: {args.target}")
    target_path = working.path(record["path"])
    if not target_path.is_file():
        raise design.DesignError(f"Missing artifact file: {record['path']}")
    return opener.open_path(target_path, root=working.root, wait=args.wait)


def _run_dag(working, args):
    all_processes = design.manifest(working)["processes"]
    status_map = {}
    affected_names = set()
    has_commits = True
    if args.base is None:
        try:
            design.Tree.open(working.root, "HEAD")
        except design.DesignError:
            has_commits = False
    if has_commits or args.base is not None:
        base_ref, _ = config.resolve_base(working, args.base)
        before = design.Tree.open(working.root, base_ref)
        report = design.impact(before, working)
        disposed = review.dispositions(working, report)
        for name in report["processes"]:
            affected_names.add(name)
            status_map[name] = {"affected": True, "review": name not in disposed}

    repro_states = repro.status_map(working)
    for name, r_state in repro_states.items():
        entry = status_map.setdefault(name, {"affected": False, "review": False})
        entry["repro_status"] = r_state["repro_status"]
        entry["duration_ms"] = r_state["duration_ms"]

    processes = pipeline.subgraph(
        all_processes,
        getattr(args, "targets", None) or None,
        upstream=getattr(args, "upstream", False),
        downstream=getattr(args, "downstream", False),
        only_affected=affected_names if getattr(args, "only_affected", False) else None,
    )
    crit = pipeline.critical_path(
        processes,
        {name: repro_states.get(name, {}).get("duration_ms", 0) for name in processes},
    )
    crit_set = set(crit["path"])
    for name in processes:
        status_map.setdefault(name, {"affected": False, "review": False})["critical"] = (
            name in crit_set
        )

    if args.format == "mermaid":
        rendered = pipeline.render_mermaid(processes)
    elif args.format == "dot":
        rendered = pipeline.render_dot(processes)
    else:
        rendered = pipeline.render_ascii(processes, status_map=status_map)

    export_info = pipeline.export_pipeline(working, force=args.force) if args.export else None
    open_info = None
    if args.open:
        target = working.path(design.PIPELINE) if args.export else pipeline.write_preview(working)
        open_info = opener.open_path(target, mermaid=True, root=working.root)
    return {
        "format": args.format,
        "graph": pipeline.layout(processes, lambda name: status_map.get(name, {})),
        "critical_path": crit,
        "rendered": rendered,
        "exported": export_info,
        "opened": open_info,
    }


def _run_repro(working, args):
    plans = repro.plan(
        working,
        targets=args.processes,
        force=args.force,
        single_item=args.single_item,
        downstream=args.downstream,
    )
    if args.dry_run:
        return {
            "passed": True,
            "dry_run": True,
            "trace_id": None,
            "stages": [
                {
                    "process": item.process,
                    "status": "would run" if item.stale else "would skip",
                    "reason": item.reason,
                    "fingerprint": item.fingerprint,
                    "duration_ms": 0,
                    "checks": [{"cmd": cmd} for cmd in item.checks],
                }
                for item in plans
            ],
        }
    return repro.execute(working, plans, keep_going=args.keep_going, trace=not args.no_trace)


def _run_edit(working, args):
    record = design.artifacts(design.manifest(working)).get(args.artifact)
    if record is None:
        raise design.DesignError(f"Unknown artifact: {args.artifact}")
    before_bytes = working.read(record["path"])
    if before_bytes is None:
        raise design.DesignError(f"Missing artifact file: {record['path']}")
    before_hash = design.sha(before_bytes)
    if args.stdin:
        updated_bytes = sys.stdin.buffer.read()
    else:
        cmd = opener.detect_text_editor(root=working.root)
        suffix = Path(record["path"]).suffix or ".txt"
        with NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(before_bytes)
        try:
            proc = subprocess.run([*cmd, str(tmp_path)], check=False)
            if proc.returncode:
                raise design.DesignError(f"Editor exited with status {proc.returncode}")
            updated_bytes = tmp_path.read_bytes()
        finally:
            tmp_path.unlink(missing_ok=True)
    if updated_bytes == before_bytes:
        return {"id": args.artifact, "path": record["path"], "changed": False, "hash": before_hash}
    current = working.read(record["path"])
    if current is None or design.sha(current) != before_hash:
        raise design.DesignError("Source changed while editing; reload and retry")
    design.atomic_write(working.path(record["path"]), updated_bytes)
    return {
        "id": args.artifact,
        "path": record["path"],
        "changed": True,
        "before_hash": before_hash,
        "hash": design.sha(updated_bytes),
    }


def _run_log(working, args):
    if args.limit < 1:
        raise design.DesignError("Log limit must be at least 1")
    checkpoints = []
    raw_tags = working.git(
        "for-each-ref",
        "--sort=-version:refname",
        "--format=%(refname:short)\t%(objectname:short)\t%(creatordate:iso-strict)\t%(subject)",
        "refs/tags/spec/v*",
    ).decode()
    for line in raw_tags.splitlines():
        tag, commit, date, subject = (line.split("\t", 3) + ["", "", "", ""])[:4]
        checkpoints.append({"tag": tag, "commit": commit, "date": date, "subject": subject})

    commits = []
    paths = [design.MANIFEST, design.LOCK]
    with suppress(design.DesignError):
        paths.extend(item["path"] for item in design.artifacts(design.manifest(working)).values())
    has_head = True
    try:
        design.Tree.open(working.root, "HEAD")
    except design.DesignError:
        has_head = False
    raw_log = (
        working.git(
            "log",
            f"-n{args.limit}",
            "--format=%H\t%h\t%cI\t%s",
            "--",
            *paths,
        ).decode()
        if has_head
        else ""
    )
    for line in raw_log.splitlines():
        full_sha, short_sha, date, subject = (line.split("\t", 3) + ["", "", "", ""])[:4]
        commits.append({"commit": full_sha, "short": short_sha, "date": date, "subject": subject})

    evidence_dir = working.root / "reports" / "evidence"
    evidence_rows = []
    if evidence_dir.is_dir():
        for file in sorted(evidence_dir.glob("*.json")):
            with suppress(design.DesignError):
                run = design.evidence_snapshot(file.read_bytes())
                evidence_rows.append(
                    {
                        "id": run["id"],
                        "provider": run["provider"],
                        "classification": run["classification"],
                        "status": run["status"],
                        "fetched_at": run["fetched_at"],
                    }
                )
        evidence_rows.sort(key=lambda row: row["fetched_at"], reverse=True)
    return {
        "checkpoints": checkpoints[: args.limit],
        "commits": commits[: args.limit],
        "evidence": evidence_rows[: args.limit],
    }


def _run_evidence(working, args):
    subcmd = args.evidence_command
    if subcmd == "list":
        return evidence.list_runs(
            working.root, provider=args.provider, classification=args.classification
        )
    if subcmd == "table":
        return evidence.experiment_table(
            working.root,
            provider=args.provider,
            classification=args.classification,
            metrics=args.metric or None,
            params=args.param or None,
            sort_by=args.sort_by,
            baseline=args.baseline,
        )
    if subcmd == "show":
        return evidence.load_run(working.root, args.selector)
    if subcmd == "diff":
        left = evidence.load_run(working.root, args.left)
        right = evidence.load_run(working.root, args.right)
        return evidence.diff_runs(left, right)
    if subcmd == "json":
        run = json.loads(Path(args.run_id).read_bytes())
        path = evidence.save_run(
            working.root,
            "json",
            run["id"],
            args.classification,
            run.get("metrics", {}),
            run.get("parameters", {}),
            run,
        )
        return str(path.relative_to(working.root))
    path = evidence.import_run(
        working.root,
        subcmd,
        args.run_id,
        args.classification,
        metrics=args.metric,
        parameters=args.parameter,
        tracking_uri=args.tracking_uri,
    )
    return str(path.relative_to(working.root))


def _run_exp(working, args):
    subcmd = args.exp_command
    if subcmd in {"show", "table", "list"}:
        return evidence.experiment_table(
            working.root,
            provider=args.provider,
            classification=args.classification,
            metrics=args.metric or None,
            params=args.param or None,
            sort_by=args.sort_by,
            baseline=args.baseline,
        )
    if subcmd == "diff":
        left = evidence.load_run(working.root, args.left)
        right = evidence.load_run(working.root, args.right)
        return evidence.diff_runs(left, right)
    raise design.DesignError(f"Unknown exp command: {subcmd}")


def _run_trace(working, args):
    items = getattr(args, "trace_args", None) or []
    if not items:
        return evidence.traces(working.root)
    action = items[0]
    if action == "list" and len(items) == 1:
        return {"traces": [evidence.summarize_trace(t) for t in evidence.traces(working.root)]}
    if action == "show":
        if len(items) != 2:
            raise design.DesignError("Usage: spec trace show <trace_id>")
        tr = evidence.load_trace(working.root, items[1])
        return {"trace": tr, "summary": evidence.summarize_trace(tr)}
    if action == "diff":
        if len(items) != 3:
            raise design.DesignError("Usage: spec trace diff <left_id> <right_id>")
        left = evidence.load_trace(working.root, items[1])
        right = evidence.load_trace(working.root, items[2])
        return evidence.diff_traces(left, right)
    path = Path(action)
    return str(evidence.save_trace(working.root, json.loads(path.read_bytes())))


def _store_result(
    *,
    source,
    destination,
    source_digest="",
    dry_run=False,
    status,
    verified,
    counts=None,
    digests=None,
    failures=None,
    error=None,
):
    result = {
        "source": source,
        "destination": destination,
        "source_digest": source_digest,
        "dry_run": dry_run,
        "status": status,
        "verified": verified,
        "counts": counts or {},
        "digests": digests or {},
        "failures": failures or [],
    }
    if error is not None:
        result["error"] = error
    return result


def _run_store_migrate(args):
    try:
        report = migration.migrate(args.source, args.destination, apply=not args.dry_run)
    except migration.MigrationError as exc:
        return _store_result(
            source=args.source,
            destination=args.destination,
            dry_run=args.dry_run,
            status="error",
            verified=False,
            error=str(exc),
        )
    return report.to_dict()


def _verify_store(destination):
    dest = Path(destination)

    def error_result(message):
        return _store_result(
            source="",
            destination=str(dest),
            status="error",
            verified=False,
            error=message,
        )

    if not dest.is_dir():
        return error_result(f"Store not found: {dest}")
    marker_path = dest / migration.MARKER
    catalog_path = dest / "catalog.sqlite3"
    if not marker_path.is_file() or not catalog_path.is_file():
        return error_result(f"Not a migrated store: {dest}")
    try:
        marker = json.loads(marker_path.read_text())
    except (OSError, ValueError) as exc:
        return error_result(f"Completion marker {marker_path} is unreadable: {exc}")
    if not isinstance(marker, dict):
        return error_result(f"Completion marker {marker_path} is not a migration report")
    counts_expected = marker.get("counts")
    digests_expected = marker.get("digests")
    boards_expected = digests_expected.get("boards") if isinstance(digests_expected, dict) else None
    reviews_expected = (
        digests_expected.get("reviews") if isinstance(digests_expected, dict) else None
    )
    if (
        not isinstance(counts_expected, dict)
        or any(not isinstance(value, int) for value in counts_expected.values())
        or not isinstance(boards_expected, dict)
        or not isinstance(reviews_expected, dict)
        or any(not isinstance(value, str) for value in boards_expected.values())
        or any(not isinstance(value, str) for value in reviews_expected.values())
        or not isinstance(marker.get("source_digest"), str)
    ):
        return error_result(f"Completion marker {marker_path} is not a migration report")
    source = marker.get("source") if isinstance(marker.get("source"), str) else ""
    try:
        store = SceneStore(FilesystemObjectStore(dest), Catalog(catalog_path))
    except (OSError, sqlite3.Error, CatalogError) as exc:
        return _store_result(
            source=source,
            destination=str(dest),
            source_digest=marker["source_digest"],
            status="failed",
            verified=False,
            counts=counts_expected,
            digests=digests_expected,
            failures=[f"catalog is unreadable: {exc}"],
        )
    failures = []
    if marker.get("status") != "applied":
        failures.append(f"completion marker status is {marker.get('status')!r}, expected 'applied'")
    if marker.get("verified") is not True:
        failures.append("completion marker does not record a verified migration")
    try:
        with store.catalog.read() as db:
            refs = store.catalog.list_refs(db)
            cursor = store.catalog.cursor(db, migration.CURSOR)
            change_objects = {
                board_id: [row["object"] for row in store.catalog.changes(db, board_id)]
                for board_id in boards_expected
            }
            creation_receipts = store.catalog.receipts(db, migration.CREATE_SCOPE)
            review_receipts = store.catalog.receipts(db, migration.OPERATION_SCOPE)
            catalog_objects = db.execute("SELECT COUNT(*) FROM objects").fetchone()[0]
    except (sqlite3.Error, CatalogError) as exc:
        return _store_result(
            source=source,
            destination=str(dest),
            source_digest=marker["source_digest"],
            status="failed",
            verified=False,
            counts=counts_expected,
            digests=digests_expected,
            failures=[*failures, f"catalog is unreadable: {exc}"],
        )
    if cursor != marker["source_digest"]:
        failures.append(
            f"cursor {migration.CURSOR} records {cursor}, "
            f"the completion marker records {marker['source_digest']}"
        )
    object_digests = set()
    for board_id, digest in boards_expected.items():
        ref_name = SceneStore.ref_name(board_id)
        if refs.get(ref_name) != digest:
            failures.append(
                f"board {board_id}: ref points at {refs.get(ref_name)}, marker records {digest}"
            )
        object_digests.add(digest)
        try:
            problems = store.verify(digest)
            object_digests.update(store.referenced_digests(digest))
        except (ObjectStoreError, SceneError) as exc:
            failures.append(f"board {board_id}: {exc}")
        else:
            failures.extend(f"board {board_id}: {problem}" for problem in problems)
    for review_id, digest in reviews_expected.items():
        ref_name = f"review:{review_id}"
        if refs.get(ref_name) != digest:
            failures.append(
                f"review {review_id}: ref points at {refs.get(ref_name)}, marker records {digest}"
            )
        object_digests.add(digest)
        try:
            manifest = json.loads(store.objects.get(digest))
            state_digest = manifest["parts"]["state"]["digest"]
            object_digests.add(state_digest)
            stored = json.loads(store.objects.get(state_digest))
        except (ObjectStoreError, ValueError, KeyError, TypeError) as exc:
            failures.append(f"review {review_id}: {exc}")
            continue
        snapshot = stored.get("snapshot") if isinstance(stored, dict) else None
        pinned = snapshot.get("board") if isinstance(snapshot, dict) else None
        pinned_id = pinned.get("id") if isinstance(pinned, dict) else None
        if (
            not isinstance(manifest, dict)
            or not isinstance(stored, dict)
            or manifest.get("board_id") != pinned_id
            or manifest.get("digest") != stored.get("digest")
        ):
            failures.append(f"review {review_id}: manifest does not match the stored review")
        if not isinstance(snapshot, dict):
            failures.append(f"review {review_id}: stored state has no pinned snapshot")
        else:
            try:
                recomputed = design.digest(snapshot)
            except (TypeError, ValueError) as exc:
                failures.append(f"review {review_id}: snapshot is not encodable ({exc})")
            else:
                if recomputed != stored.get("digest"):
                    failures.append(
                        f"review {review_id}: stored snapshot does not hash to its recorded digest"
                    )
    for name in sorted(refs):
        kind, _, identifier = name.partition(":")
        expected = None
        if kind == "board":
            expected = boards_expected
        elif kind == "review":
            expected = reviews_expected
        if expected is not None and identifier not in expected:
            failures.append(f"catalog ref {name} is not in the completion marker")
    for digests in change_objects.values():
        object_digests.update(digests)
    for digest in sorted(object_digests):
        try:
            store.objects.get(digest)
        except ObjectStoreError as exc:
            failures.append(f"object {digest}: {exc}")
    counts = {
        "boards": sum(1 for name in refs if name.startswith("board:")),
        "changes": sum(len(digests) for digests in change_objects.values()),
        "reviews": sum(1 for name in refs if name.startswith("review:")),
        "creation_receipts": len(creation_receipts),
        "review_receipts": len(review_receipts),
        "objects": catalog_objects,
    }
    for key, expected in counts_expected.items():
        if key in counts and counts[key] != expected:
            failures.append(f"count {key} is {counts[key]}, marker records {expected}")
    failures = list(dict.fromkeys(failures))
    verified = not failures
    return _store_result(
        source=source,
        destination=str(dest),
        source_digest=marker["source_digest"],
        status="verified" if verified else "failed",
        verified=verified,
        counts=counts,
        digests=digests_expected,
        failures=failures,
    )


def _open_store_versioning(args):
    destination = getattr(args, "destination", None)
    if not destination:
        return None, {"error": "A store directory is required (--to)", "destination": ""}
    dest = Path(destination)
    if not dest.is_dir() or not (dest / "catalog.sqlite3").is_file():
        return None, {"error": f"Store not found: {dest}", "destination": str(dest)}
    try:
        return StoreVersioning(dest), None
    except (OSError, sqlite3.Error, CatalogError) as exc:
        return None, {"error": f"Store is unreadable: {dest}: {exc}", "destination": str(dest)}


def _versioning_error(args, exc):
    return {"error": str(exc), "destination": str(getattr(args, "destination", "") or "")}


def _run_store_snapshot(args):
    service, error = _open_store_versioning(args)
    if error is not None:
        return error
    try:
        result = service.snapshot(args.message, args.actor)
    except (VersioningError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return _versioning_error(args, exc)
    return {**result, "destination": str(args.destination)}


def _run_store_log(args):
    if args.limit is not None and args.limit < 1:
        return {
            "error": "Store log limit must be at least 1",
            "destination": str(args.destination),
        }
    service, error = _open_store_versioning(args)
    if error is not None:
        return error
    try:
        snapshots = service.list_snapshots()
    except (VersioningError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return _versioning_error(args, exc)
    snapshots = list(reversed(snapshots))
    if args.limit is not None:
        snapshots = snapshots[: args.limit]
    return {
        "destination": str(args.destination),
        "snapshots": snapshots,
        "count": len(snapshots),
    }


def _run_store_show(args):
    service, error = _open_store_versioning(args)
    if error is not None:
        return error
    try:
        result = service.show_snapshot(args.digest)
    except (VersioningError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return _versioning_error(args, exc)
    return {**result, "destination": str(args.destination)}


def _run_store_branch_create(args):
    service, error = _open_store_versioning(args)
    if error is not None:
        return error
    try:
        result = service.create_branch(args.name, args.from_snapshot)
    except (VersioningError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return _versioning_error(args, exc)
    return {**result, "destination": str(args.destination)}


def _run_store_branch_list(args):
    service, error = _open_store_versioning(args)
    if error is not None:
        return error
    try:
        branches = service.list_branches()
        current = service.current_branch()
    except (VersioningError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return _versioning_error(args, exc)
    return {
        "destination": str(args.destination),
        "branches": branches,
        "count": len(branches),
        "current_branch": current,
    }


def _run_store_branch_switch(args):
    service, error = _open_store_versioning(args)
    if error is not None:
        return error
    try:
        result = service.switch_branch(args.name)
    except (VersioningError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return _versioning_error(args, exc)
    return {**result, "destination": str(args.destination)}


def _run_store_branch(args):
    if args.store_branch_command == "create":
        return _run_store_branch_create(args)
    if args.store_branch_command == "list":
        return _run_store_branch_list(args)
    if args.store_branch_command == "switch":
        return _run_store_branch_switch(args)
    raise design.DesignError(f"Unknown store branch command: {args.store_branch_command}")


def _run_store_restore(args):
    service, error = _open_store_versioning(args)
    if error is not None:
        return error
    try:
        result = service.restore_board(args.board_id, args.digest)
    except (VersioningError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return _versioning_error(args, exc)
    return {**result, "destination": str(args.destination)}


def _run_store_merge(args):
    service, error = _open_store_versioning(args)
    if error is not None:
        return {**error, "conflicts": []}
    try:
        result = service.merge_branch(args.branch, args.actor, args.message)
    except MergeConflict as exc:
        return {
            "error": str(exc),
            "conflicts": exc.conflicts,
            "destination": str(args.destination),
            "branch": args.branch,
            "status": "conflict",
        }
    except MergeError as exc:
        return {
            "error": str(exc),
            "conflicts": [],
            "destination": str(args.destination),
            "branch": args.branch,
            "status": "error",
        }
    except Exception as exc:
        return {
            "error": str(exc),
            "conflicts": [],
            "destination": str(args.destination),
            "branch": args.branch,
            "status": "error",
        }
    return {**result, "destination": str(args.destination)}


def _run_store_sync(args):
    try:
        report = sync_stores(args.source, args.destination)
    except (SyncError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return {
            "error": str(exc),
            "conflicts": [],
            "source": str(args.source),
            "destination": str(args.destination),
            "objects_copied": 0,
            "objects_present": 0,
            "refs_moved": 0,
            "refs_skipped": 0,
        }
    except Exception as exc:
        return {
            "error": str(exc),
            "conflicts": [],
            "source": str(args.source),
            "destination": str(args.destination),
            "objects_copied": 0,
            "objects_present": 0,
            "refs_moved": 0,
            "refs_skipped": 0,
        }
    return {
        **report.to_dict(),
        "source": str(args.source),
        "destination": str(args.destination),
    }


def _run_store_gc(args):
    destination = Path(args.destination)
    base = {
        "destination": str(destination),
        "examined": 0,
        "referenced": 0,
        "deleted": [],
        "kept_recent": [],
        "kept_no_delete": [],
        "dry_run": bool(args.dry_run),
    }
    if not (destination / "catalog.sqlite3").is_file():
        return {**base, "error": f"Not a store directory: {destination}"}
    try:
        report = collect_garbage(
            destination, dry_run=args.dry_run, grace_seconds=args.grace_seconds
        )
    except (ValueError, ObjectStoreError, OSError, sqlite3.Error, CatalogError) as exc:
        return {**base, "error": str(exc)}
    return {
        **base,
        "examined": report.examined,
        "referenced": report.referenced,
        "deleted": report.deleted,
        "kept_recent": report.kept_recent,
        "kept_no_delete": report.kept_no_delete,
        "status": "dry-run" if report.dry_run else "collected",
    }


def _run_store(args):
    if args.store_command == "migrate":
        return _run_store_migrate(args)
    if args.store_command == "verify":
        return _verify_store(args.destination)
    if args.store_command == "snapshot":
        return _run_store_snapshot(args)
    if args.store_command == "log":
        return _run_store_log(args)
    if args.store_command == "show":
        return _run_store_show(args)
    if args.store_command == "branch":
        return _run_store_branch(args)
    if args.store_command == "restore":
        return _run_store_restore(args)
    if args.store_command == "merge":
        return _run_store_merge(args)
    if args.store_command == "sync":
        return _run_store_sync(args)
    if args.store_command == "gc":
        return _run_store_gc(args)
    raise design.DesignError(f"Unknown store command: {args.store_command}")


def _subcommands(node):
    for action in node._actions:
        if isinstance(action, argparse._SubParsersAction):
            return {name: _subcommands(sub) for name, sub in action.choices.items()}
    return {}


def _completion_script(shell):
    tree = _subcommands(parser())
    top = " ".join(sorted(tree))
    nested = {cmd: " ".join(sorted(subs)) for cmd, subs in sorted(tree.items()) if subs}
    if shell == "bash":
        cases = "\n".join(
            f'        {cmd}) COMPREPLY=( $(compgen -W "{words}" -- "$cur") ); return ;;'
            for cmd, words in nested.items()
        )
        return (
            "_spec_complete() {\n"
            '    local cur="${COMP_WORDS[COMP_CWORD]}"\n'
            '    if [ "$COMP_CWORD" -eq 1 ]; then\n'
            f'        COMPREPLY=( $(compgen -W "{top}" -- "$cur") )\n'
            "        return\n"
            "    fi\n"
            '    case "${COMP_WORDS[1]}" in\n'
            f"{cases}\n"
            "    esac\n"
            "}\n"
            "complete -F _spec_complete spec\n"
        )
    if shell == "zsh":
        cases = "\n".join(
            f"        {cmd}) _values 'subcommand' {words} ;;" for cmd, words in nested.items()
        )
        return (
            "#compdef spec\n"
            "_spec() {\n"
            "    local -a commands\n"
            f"    commands=({top})\n"
            "    if (( CURRENT == 2 )); then\n"
            "        _describe 'command' commands\n"
            "        return\n"
            "    fi\n"
            '    case "$words[2]" in\n'
            f"{cases}\n"
            "    esac\n"
            "}\n"
            "_spec\n"
        )
    sub_lines = "\n".join(
        f"complete -c spec -n '__fish_seen_subcommand_from {cmd}' -a '{words}'"
        for cmd, words in nested.items()
    )
    return (
        "complete -c spec -f\n"
        f"complete -c spec -n '__fish_use_subcommand' -a '{top}'\n"
        f"{sub_lines}\n"
    )


def dispatch(args):
    command = args.command
    if command in {"board", "review"}:
        return board_cli.run(args)
    if command == "serve":
        board_cli.serve(args)
        return None
    if command == "store":
        return _run_store(args)
    if command == "config":
        return _run_config(args)
    if command == "doctor":
        return _run_doctor(args)
    if command == "completion":
        return _completion_script(args.shell)

    working = design.Tree.open(args.root)
    if command == "init":
        return scaffold.init(working, args.owner, args.backup)
    if command == "lock":
        lock = design.snapshot(working, strict=True)
        design.atomic_write(working.path(design.LOCK), design.json_bytes(lock))
        return f"{design.LOCK} {design.digest(lock)}"
    if command == "inventory":
        return design.manifest(working)
    if command == "show":
        return _run_show(working, args)
    if command == "open":
        return _run_open(working, args)
    if command == "dag":
        return _run_dag(working, args)
    if command in {"repro", "check"}:
        return _run_repro(working, args)
    if command == "edit":
        return _run_edit(working, args)
    if command == "log":
        return _run_log(working, args)
    if command == "checkpoint":
        if args.checkpoint_command == "list":
            return (
                working.git("tag", "--list", "spec/v*", "--sort=version:refname").decode().strip()
            )
        commit = args.commit or design.Tree.open(working.root, "HEAD").ref
        return design.approve(working, args.version, commit)
    if command == "blame":
        return design.blame(design.Tree.open(working.root, args.at), args.artifact)
    if command == "stage":
        return manifest_edit.edit_stage(
            working,
            args.process,
            add_code=args.add_code,
            rm_code=args.rm_code,
            add_check=args.add_check,
            rm_check=args.rm_check,
            add_dep=args.add_dep,
            rm_dep=args.rm_dep,
            add_evidence=args.add_evidence,
            rm_evidence=args.rm_evidence,
            add_decision=args.add_decision,
            rm_decision=args.rm_decision,
            owner=args.owner,
            backup=args.backup,
            relock=args.relock,
        )
    if command == "verify":
        base_ref, base_source = config.resolve_base(working, args.base)
        before = design.Tree.open(working.root, base_ref)
        after = design.Tree.open(working.root, args.head) if args.head else working
        result = review.verify_local(
            before, after, run_checks=args.run_checks, all_evidence=args.all_evidence
        )
        result["base_ref"] = base_ref
        result["base_source"] = base_source
        return result
    if command == "evidence":
        return _run_evidence(working, args)
    if command == "exp":
        return _run_exp(working, args)
    if command == "trace":
        return _run_trace(working, args)

    if command == "status" and args.lock:
        return _lock_status(working)

    base_source = None
    if command == "stack":
        base_ref = args.base
    elif args.base:
        base_ref, base_source = args.base, "flag"
    else:
        base_ref, base_source = config.resolve_base(working)

    before = design.Tree.open(working.root, base_ref) if base_ref else None
    after = design.Tree.open(working.root, args.head) if args.head else working
    if command == "stack":
        return review.stack_diff(before, after) if before else review.stack(after)
    if command == "status":
        result = design.impact(before, after)
        result["stack"] = review.stack_diff(before, after)
        result["dispositions"] = review.dispositions(after, result)
        result["base_ref"] = base_ref
        result["base_source"] = base_source
        result["lock_fresh"] = _lock_status(after)["fresh"]
        return result
    if command == "diff":
        ctx = review.context(before, after)
        diffs, stats = ctx["diffs"], ctx["stats"]
        if args.artifact:
            known = set(design.artifacts(design.manifest(before))) | set(
                design.artifacts(design.manifest(after))
            )
            if args.artifact not in known:
                raise design.DesignError(f"Unknown artifact: {args.artifact}")
            diffs = {args.artifact: diffs[args.artifact]} if args.artifact in diffs else {}
            stats = {args.artifact: stats[args.artifact]} if args.artifact in stats else {}
        return {"base": base_ref, "base_source": base_source, "diffs": diffs, "stats": stats}
    if command == "context":
        return review.context(before, after)
    if command == "agent-start":
        scoped = review.context(before, after)
        scoped["trace_id"] = evidence.start_agent_trace(working.root, scoped["impact"]["digest"])
        return scoped
    if command == "propose":
        proposal = json.loads(args.file.read_bytes())
        trace_id = proposal.get("trace_id")
        if trace_id:
            evidence.check_agent_trace(working.root, trace_id, proposal.get("impact"))
        try:
            path = review.save_proposal(before, after, proposal)
        except (ValueError, KeyError, TypeError) as exc:
            if trace_id:
                evidence.finish_agent_trace(working.root, trace_id, error=type(exc).__name__)
            raise
        if trace_id:
            evidence.finish_agent_trace(working.root, trace_id, proposal=path.stem)
        return str(path)
    if command == "disposition":
        if args.head:
            raise design.DesignError("Dispositions are written to the working tree")
        return review.record_disposition(before, after, args.process, args.reason)
    if command == "handoff":
        for value in (args.base, args.head):
            if not design.VERSION.fullmatch(value):
                raise design.DesignError("Handoff requires two named checkpoints")
        return review.handoff(before, after)
    raise design.DesignError(f"Unknown command {command}")


def _exit_code(args, result):
    cmd = getattr(args, "command", None)
    if cmd == "status" and getattr(args, "exit_code", False):
        if result.get("mode") == "lock":
            return 0 if result.get("fresh") else 2
        changed = any(item["change"] != "unchanged" for item in result.get("records", {}).values())
        return 2 if (changed or result.get("processes") or result.get("unmapped")) else 0
    if cmd == "diff" and getattr(args, "exit_code", False):
        return 2 if any(result.get("diffs", {}).values()) else 0
    if cmd == "store" and isinstance(result, dict):
        if result.get("error"):
            return 2
        if result.get("conflicts"):
            return 2
        if getattr(args, "store_command", None) in {"migrate", "verify"} and not result.get(
            "verified"
        ):
            return 1
    if cmd in {"doctor", "verify", "repro", "check"} and isinstance(result, dict):
        key = "ok" if cmd == "doctor" else "passed"
        if key in result and not result[key]:
            return 2
    return 0


def main():
    try:
        parsed = parser().parse_args()
        result = dispatch(parsed)
        if result is not None:
            if parsed.json:
                print(design.json_bytes(result).decode().rstrip())
            elif isinstance(result, str):
                print(result)
            elif (
                parsed.command in _NON_TTY_JSON_COMMANDS
                and not (parsed.command == "trace" and getattr(parsed, "trace_args", None))
                and not parsed.human
                and not sys.stdout.isatty()
            ):
                print(design.json_bytes(result).decode().rstrip())
            else:
                root_hint = _repo_root_or_none(parsed.root)
                print(
                    cli_format.render(
                        parsed,
                        result,
                        color=cli_format.use_color(parsed, root=root_hint),
                    )
                )
        return _exit_code(parsed, result)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"spec: {exc}", file=sys.stderr)
        return 1
