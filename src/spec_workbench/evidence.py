"""Read-only tracker adapters and metadata-only agent traces."""

import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from .design import DesignError, atomic_write, digest, json_bytes, sha

COMMIT = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})\Z")


def now():
    return datetime.now(UTC).isoformat()


def public_url(value):
    if not value:
        return None
    url = urlsplit(value)
    if url.scheme not in {"http", "https"} or not url.hostname:
        return None
    fragment = (
        url.fragment if re.fullmatch(r"/experiments/[0-9]+/runs/[a-f0-9]+", url.fragment) else ""
    )
    return urlunsplit((url.scheme, url.netloc.rsplit("@", 1)[-1], url.path, "", fragment))


def save_run(root, provider, run_id, classification, metrics, params, fields=None):
    fields = fields or {}
    if len(run_id) > 250 or not re.fullmatch(r"[a-zA-Z0-9_.\-/]+", run_id):
        raise DesignError("Invalid run ID")
    if classification not in {"synthetic", "diagnostic", "measured"}:
        raise DesignError("Choose synthetic, diagnostic, or measured evidence")
    run = {
        "provider": provider,
        "id": run_id,
        "classification": classification,
        "fetched_at": now(),
        "source": public_url(fields.get("source")),
        "status": fields.get("status", "unknown"),
        "metrics": metrics,
        "parameters": params,
        "environment": fields.get("environment") or {},
        "provenance": {
            key: fields.get(key) or None for key in ("commit", "config", "data", "checkpoint")
        },
    }
    commit = run["provenance"]["commit"]
    if commit and not COMMIT.fullmatch(commit):
        raise DesignError("Run commit must be a full Git commit ID")
    fingerprint = digest(run)
    out = Path(root) / "reports" / "evidence" / f"{provider}-{fingerprint}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(out, json_bytes({"schema": 1, "digest": fingerprint, "run": run}))
    return out


def import_run(root, provider, run_id, classification, *, metrics, parameters, tracking_uri=None):
    if provider == "mlflow":
        try:
            from mlflow.tracking import MlflowClient
        except ImportError as exc:
            raise DesignError("Install the mlflow extra to import runs") from exc
        run = MlflowClient(tracking_uri=tracking_uri).get_run(run_id)
        values, params, tags = run.data.metrics, run.data.params, run.data.tags
        uri = public_url(tracking_uri or os.environ.get("MLFLOW_TRACKING_URI"))
        source = (
            f"{uri.rstrip('/')}/#/experiments/{run.info.experiment_id}/runs/{run_id}"
            if uri
            else None
        )
        status = run.info.status
        commit = tags.get("spec.commit") or tags.get("mlflow.source.git.commit")
    elif provider == "wandb":
        try:
            import wandb
        except ImportError as exc:
            raise DesignError("Install the wandb extra to import runs") from exc
        run = wandb.Api().run(run_id)
        values, params, tags = run.summary, run.config, run.config
        source, status = run.url, run.state
        commit = tags.get("spec.commit") or run.commit
    else:
        raise DesignError(f"Unknown provider {provider}")
    fields = {"source": source, "status": status, "commit": commit}
    fields.update({key: tags.get(f"spec.{key}") for key in ("config", "data", "checkpoint")})
    observed = tags.get("spec.environment")
    if isinstance(observed, str):
        observed = json.loads(observed)
    if isinstance(observed, dict):
        fields["environment"] = observed
    return save_run(
        root,
        provider,
        run_id,
        classification,
        {key: values[key] for key in metrics if key in values},
        {key: params[key] for key in parameters if key in params},
        fields,
    )


KINDS = {"handoff", "model", "tool", "validation", "retry", "result"}
STATUSES = {"ok", "error", "unavailable"}


def label(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_. /:-]{1,100}", value):
        raise DesignError("Trace labels must contain only short identifiers or names")
    return value


def clean_trace(value):
    if value.get("schema") != 1:
        raise DesignError("Expected trace schema 1")
    names = set()
    spans = []
    for entry in value["spans"]:
        span = {
            key: entry.get(key)
            for key in (
                "id",
                "parent",
                "kind",
                "name",
                "status",
                "started_at",
                "duration_ms",
                "error_type",
            )
        }
        uid = label(span["id"])
        label(span["name"])
        if uid in names or (span["parent"] is not None and span["parent"] not in names):
            raise DesignError("Duplicate span ID or missing parent")
        if span["kind"] not in KINDS or span["status"] not in STATUSES:
            raise DesignError("Invalid span kind or status")
        if span["error_type"] is not None:
            label(span["error_type"])
        span["started_at"] = datetime.fromisoformat(span["started_at"]).isoformat()
        if type(span["duration_ms"]) is not int or span["duration_ms"] < 0:
            raise DesignError("Invalid span duration")
        span["links"] = [label(item) for item in entry.get("links", [])]
        spans.append(span)
        names.add(uid)
    return {"schema": 1, "id": label(value["id"]), "impact": label(value["impact"]), "spans": spans}


def save_trace(root, value):
    trace = clean_trace(value)
    directory = Path(root) / ".spec-workbench" / "traces"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{sha(trace['id'].encode())}.json"
    atomic_write(path, json_bytes(trace))
    return path


def traces(root):
    directory = Path(root) / ".spec-workbench" / "traces"
    return [clean_trace(json.loads(file.read_bytes())) for file in sorted(directory.glob("*.json"))]


@dataclass
class Trace:
    """Instrument one agent run. Span names and links must be metadata."""

    root: Path
    impact: str

    def __post_init__(self):
        self.id = uuid4().hex
        self.spans = []

    @contextmanager
    def span(self, kind, name, *, parent=None, links=()):
        started = time.monotonic_ns()
        entry = {
            "id": uuid4().hex,
            "parent": parent,
            "kind": kind,
            "name": label(name),
            "status": "ok",
            "started_at": now(),
            "duration_ms": 0,
            "links": list(links),
        }
        self.spans.append(entry)
        try:
            yield entry["id"]
        except BaseException as exc:
            entry["status"] = "error"
            entry["error_type"] = type(exc).__name__
            raise
        finally:
            # At least 1 ms: rounding still reports 0 for a span that ran in a
            # few hundred microseconds, and a trace full of 0 ms spans draws a
            # waterfall with no width. The caller records elapsed milliseconds, so
            # the readback says the span ran instead of claiming it never did.
            elapsed = (time.monotonic_ns() - started) / 1_000_000
            entry["duration_ms"] = max(1, round(elapsed))
            self.save()

    def save(self):
        return save_trace(
            self.root, {"schema": 1, "id": self.id, "impact": self.impact, "spans": self.spans}
        )


def start_agent_trace(root, impact):
    trace = Trace(root, impact)
    with trace.span("handoff", "Export design context", links=(impact,)):
        pass
    trace.spans.append(
        {
            "id": uuid4().hex,
            "parent": trace.spans[0]["id"],
            "kind": "model",
            "name": "External agent intermediate steps",
            "status": "unavailable",
            "started_at": now(),
            "duration_ms": 0,
            "links": [],
        }
    )
    trace.save()
    return trace.id


def check_agent_trace(root, trace_id, impact):
    if not re.fullmatch(r"[0-9a-f]{32}", trace_id):
        raise DesignError("Invalid agent trace ID")
    path = Path(root) / ".spec-workbench" / "traces" / f"{sha(trace_id.encode())}.json"
    if not path.is_file():
        raise DesignError("Agent handoff trace was not found")
    trace = clean_trace(json.loads(path.read_bytes()))
    if trace["impact"] != impact:
        raise DesignError("The proposal does not match the agent handoff trace")
    return trace


def finish_agent_trace(root, trace_id, *, error=None, proposal=None):
    path = Path(root) / ".spec-workbench" / "traces" / f"{sha(trace_id.encode())}.json"
    trace = clean_trace(json.loads(path.read_bytes()))
    root_id = trace["spans"][0]["id"]
    result_id = uuid4().hex
    timestamp = now()
    trace["spans"].extend(
        [
            {
                "id": result_id,
                "parent": root_id,
                "kind": "result",
                "name": "Receive agent result",
                "status": "ok",
                "started_at": timestamp,
                "duration_ms": 0,
                "links": [proposal] if proposal else [],
            },
            {
                "id": uuid4().hex,
                "parent": result_id,
                "kind": "validation",
                "name": "Validate proposal against design impact",
                "status": "error" if error else "ok",
                "error_type": error,
                "started_at": timestamp,
                "duration_ms": 0,
                "links": [trace["impact"]],
            },
        ]
    )
    return save_trace(root, trace)
