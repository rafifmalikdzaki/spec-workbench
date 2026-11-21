"""CLI for design work and review."""

import argparse
import json
import sys
from pathlib import Path

from . import board_cli, design, evidence, review, scaffold


def parser():
    cli = argparse.ArgumentParser(prog="spec", description=__doc__)
    cli.add_argument("--root", default=".", help="Study repository")
    sub = cli.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--owner", required=True)
    init.add_argument("--backup", required=True)
    sub.add_parser("lock")
    sub.add_parser("inventory")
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
        action = sub.add_parser(cmd)
        action.add_argument("--from", dest="base", required=cmd != "stack")
        action.add_argument("--to", dest="head", required=cmd == "handoff")
        if cmd == "propose":
            action.add_argument("file", type=Path)
        if cmd == "disposition":
            action.add_argument("process")
            action.add_argument("reason")
        if cmd == "diff":
            action.add_argument("--artifact")
        if cmd in {"status", "diff", "stack"}:
            action.add_argument("--json", action="store_true")
    blame = sub.add_parser("blame")
    blame.add_argument("artifact")
    blame.add_argument("--at", default="HEAD")
    checkpoint = sub.add_parser("checkpoint")
    actions = checkpoint.add_subparsers(dest="checkpoint_command", required=True)
    actions.add_parser("list")
    approval = actions.add_parser("approve")
    approval.add_argument("version")
    approval.add_argument("--commit", required=True)
    run = sub.add_parser("evidence")
    run.add_argument("provider", choices=("mlflow", "wandb", "json"))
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
    trace = sub.add_parser("trace")
    trace.add_argument("file", nargs="?", type=Path)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8790)
    serve.add_argument("--bind", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    serve.add_argument("--shared-members", type=Path)
    serve.add_argument("--origin", help="HTTPS origin for a shared workspace")
    board_cli.add_arguments(cli, sub)
    return cli


def dispatch(args):
    command = args.command
    if command in {"board", "review"}:
        return board_cli.run(args)
    if command == "serve":
        board_cli.serve(args)
        return None
    working = design.Tree.open(args.root)
    if command == "init":
        return scaffold.init(working, args.owner, args.backup)
    if command == "lock":
        lock = design.snapshot(working, strict=True)
        design.atomic_write(working.path(design.LOCK), design.json_bytes(lock))
        return f"{design.LOCK} {design.digest(lock)}"
    if command == "inventory":
        return design.manifest(working)
    if command == "checkpoint":
        if args.checkpoint_command == "list":
            return (
                working.git("tag", "--list", "spec/v*", "--sort=version:refname").decode().strip()
            )
        return design.approve(working, args.version, args.commit)
    if command == "blame":
        return design.blame(design.Tree.open(working.root, args.at), args.artifact)
    if command == "evidence":
        if args.provider == "json":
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
        else:
            path = evidence.import_run(
                working.root,
                args.provider,
                args.run_id,
                args.classification,
                metrics=args.metric,
                parameters=args.parameter,
                tracking_uri=args.tracking_uri,
            )
        return str(path.relative_to(working.root))
    if command == "trace":
        if not args.file:
            return evidence.traces(working.root)
        return str(evidence.save_trace(working.root, json.loads(args.file.read_bytes())))
    before = design.Tree.open(working.root, args.base) if args.base else None
    after = design.Tree.open(working.root, args.head) if args.head else working
    if command == "stack":
        result = review.stack_diff(before, after) if before else review.stack(after)
        if args.json:
            return result
        versions = result if before else result["versions"]
        return "\n".join(f"{key}  {value}" for key, value in versions.items())
    if command == "status":
        result = design.impact(before, after)
        result["stack"] = review.stack_diff(before, after)
        if args.json:
            return result
        stages = "\n".join(
            f"{key}: {', '.join(value)}" for key, value in result["processes"].items()
        )
        files = "\n".join(
            f"{value['change']:9} {key}"
            for key, value in result["records"].items()
            if value["change"] != "unchanged"
        )
        unmapped = "\n".join(f"unmapped  {path}" for path in result["unmapped"])
        return "\n".join(filter(None, [f"Impact {result['digest']}", files, stages, unmapped]))
    if command == "diff":
        result = review.context(before, after)["diffs"]
        if args.artifact:
            return result.get(args.artifact, "")
        return result if args.json else "\n".join(result.values())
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


def main():
    try:
        result = dispatch(parser().parse_args())
        if result is not None:
            print(
                result if isinstance(result, str) else design.json_bytes(result).decode().rstrip()
            )
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"spec: {exc}", file=sys.stderr)
        return 1
    return 0
