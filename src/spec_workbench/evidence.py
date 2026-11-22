"""Read-only tracker adapters and metadata-only agent traces."""

import json
import math
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from .design import DesignError, atomic_write, digest, evidence_snapshot, json_bytes, sha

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
        raw_metrics = entry.get("metrics")
        if raw_metrics is not None:
            if not isinstance(raw_metrics, dict):
                raise DesignError("Span metrics must be an object")
            clean_metrics = {}
            for m_key, m_val in sorted(raw_metrics.items()):
                label(m_key)
                if not _is_number(m_val) or not math.isfinite(m_val):
                    raise DesignError(f"Span metric {m_key!r} must be a finite number")
                clean_metrics[m_key] = m_val
            if clean_metrics:
                span["metrics"] = clean_metrics
        raw_attrs = entry.get("attributes")
        if raw_attrs is not None:
            if not isinstance(raw_attrs, dict):
                raise DesignError("Span attributes must be an object")
            clean_attrs = {}
            for a_key, a_val in sorted(raw_attrs.items()):
                label(a_key)
                label(a_val)
                clean_attrs[a_key] = a_val
            if clean_attrs:
                span["attributes"] = clean_attrs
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
    if not directory.is_dir():
        return []
    return [clean_trace(json.loads(file.read_bytes())) for file in sorted(directory.glob("*.json"))]


def load_trace(root, selector):
    items = traces(root)
    exact = [
        item for item in items if item["id"] == selector or sha(item["id"].encode()) == selector
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise DesignError(f"Ambiguous trace selector: {selector}")
    if len(selector) >= 4:
        prefixed = [
            item
            for item in items
            if item["id"].startswith(selector) or sha(item["id"].encode()).startswith(selector)
        ]
        if len(prefixed) == 1:
            return prefixed[0]
        if len(prefixed) > 1:
            raise DesignError(f"Ambiguous trace selector: {selector}")
    raise DesignError(f"Trace not found: {selector}")


def summarize_trace(trace):
    clean = clean_trace(trace)
    spans = clean["spans"]
    if not spans:
        return {
            "id": clean["id"],
            "impact": clean["impact"],
            "span_count": 0,
            "total_duration_ms": 0,
            "self_time_by_kind": {},
            "status_counts": {"ok": 0, "error": 0, "unavailable": 0},
            "error_spans": [],
            "validation_total": 0,
            "validation_passed": 0,
            "metrics": {},
        }
    starts = [int(datetime.fromisoformat(s["started_at"]).timestamp() * 1000) for s in spans]
    origin = min(starts)
    total_ms = max(
        (start - origin) + int(span["duration_ms"])
        for start, span in zip(starts, spans, strict=True)
    )
    children_sum = {}
    for span in spans:
        parent = span.get("parent")
        if parent is not None:
            children_sum[parent] = children_sum.get(parent, 0) + int(span["duration_ms"])
    self_by_kind = {}
    status_counts = {"ok": 0, "error": 0, "unavailable": 0}
    error_spans = []
    val_total = 0
    val_passed = 0
    agg_metrics = {}
    for span in spans:
        self_ms = max(0, int(span["duration_ms"]) - children_sum.get(span["id"], 0))
        kind = span["kind"]
        self_by_kind[kind] = self_by_kind.get(kind, 0) + self_ms
        st = span["status"]
        status_counts[st] = status_counts.get(st, 0) + 1
        if st == "error":
            error_spans.append(span["name"])
        if kind == "validation":
            val_total += 1
            if st == "ok":
                val_passed += 1
        for m_key, m_val in (span.get("metrics") or {}).items():
            agg_metrics[m_key] = agg_metrics.get(m_key, 0) + m_val
    return {
        "id": clean["id"],
        "impact": clean["impact"],
        "span_count": len(spans),
        "total_duration_ms": total_ms,
        "self_time_by_kind": self_by_kind,
        "status_counts": status_counts,
        "error_spans": error_spans,
        "validation_total": val_total,
        "validation_passed": val_passed,
        "metrics": agg_metrics,
    }


def diff_traces(left, right):
    left_sum = summarize_trace(left)
    right_sum = summarize_trace(right)

    def keyed_spans(trace):
        counts = {}
        mapping = {}
        order = []
        for span in trace["spans"]:
            base_key = (span["kind"], span["name"])
            idx = counts.get(base_key, 0)
            counts[base_key] = idx + 1
            full_key = (span["kind"], span["name"], idx)
            mapping[full_key] = span
            order.append(full_key)
        return mapping, order

    left_map, left_order = keyed_spans(left)
    right_map, right_order = keyed_spans(right)
    all_keys = list(left_order) + [k for k in right_order if k not in left_map]
    span_diffs = []
    for key in all_keys:
        kind, name, _ = key
        l_span = left_map.get(key)
        r_span = right_map.get(key)
        if l_span and r_span:
            b_ms = int(l_span["duration_ms"])
            a_ms = int(r_span["duration_ms"])
            span_diffs.append(
                {
                    "kind": kind,
                    "name": name,
                    "change": "matched",
                    "before_ms": b_ms,
                    "after_ms": a_ms,
                    "delta_ms": a_ms - b_ms,
                    "before_status": l_span["status"],
                    "after_status": r_span["status"],
                    "status_changed": l_span["status"] != r_span["status"],
                }
            )
        elif r_span:
            a_ms = int(r_span["duration_ms"])
            span_diffs.append(
                {
                    "kind": kind,
                    "name": name,
                    "change": "added",
                    "before_ms": None,
                    "after_ms": a_ms,
                    "delta_ms": a_ms,
                    "before_status": None,
                    "after_status": r_span["status"],
                    "status_changed": True,
                }
            )
        elif l_span:
            b_ms = int(l_span["duration_ms"])
            span_diffs.append(
                {
                    "kind": kind,
                    "name": name,
                    "change": "removed",
                    "before_ms": b_ms,
                    "after_ms": None,
                    "delta_ms": -b_ms,
                    "before_status": l_span["status"],
                    "after_status": None,
                    "status_changed": True,
                }
            )

    metric_diffs = {}
    for m_key in sorted(left_sum["metrics"].keys() | right_sum["metrics"].keys()):
        b_val = left_sum["metrics"].get(m_key)
        a_val = right_sum["metrics"].get(m_key)
        delta = (a_val - b_val) if (_is_number(b_val) and _is_number(a_val)) else None
        metric_diffs[m_key] = {"before": b_val, "after": a_val, "delta": delta}

    return {
        "left": left_sum,
        "right": right_sum,
        "impact_changed": left_sum["impact"] != right_sum["impact"],
        "duration_delta_ms": right_sum["total_duration_ms"] - left_sum["total_duration_ms"],
        "metrics": metric_diffs,
        "spans": span_diffs,
    }


@dataclass
class Trace:
    """Instrument one agent run. Span names and links must be metadata."""

    root: Path
    impact: str

    def __post_init__(self):
        self.id = uuid4().hex
        self.spans = []

    @contextmanager
    def span(self, kind, name, *, parent=None, links=(), metrics=None, attributes=None):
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
        if metrics:
            entry["metrics"] = dict(metrics)
        if attributes:
            entry["attributes"] = dict(attributes)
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


def _run_entry(root, file):
    run = evidence_snapshot(file.read_bytes())
    return {
        "file": file.name,
        "path": str(file.relative_to(Path(root))),
        "digest": digest(run),
        "id": run["id"],
        "provider": run["provider"],
        "classification": run["classification"],
        "status": run["status"],
        "commit": run["provenance"]["commit"],
        "fetched_at": run["fetched_at"],
        "metrics": run["metrics"],
        "parameters": run["parameters"],
        "provenance": run["provenance"],
        "source": run["source"],
    }


def list_runs(root, *, provider=None, classification=None):
    directory = Path(root) / "reports" / "evidence"
    if not directory.is_dir():
        return []
    rows = []
    for file in sorted(directory.glob("*.json")):
        entry = _run_entry(root, file)
        if provider and entry["provider"] != provider:
            continue
        if classification and entry["classification"] != classification:
            continue
        rows.append(entry)
    rows.sort(key=lambda item: (item["fetched_at"], item["id"]), reverse=True)
    return rows


def load_run(root, selector):
    rows = list_runs(root)
    exact = [
        row
        for row in rows
        if selector in {row["file"], Path(row["file"]).stem, row["id"], row["digest"]}
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise DesignError(f"Ambiguous evidence selector: {selector}")
    if len(selector) >= 6:
        prefixed = [
            row
            for row in rows
            if row["digest"].startswith(selector) or Path(row["file"]).stem.startswith(selector)
        ]
        if len(prefixed) == 1:
            return prefixed[0]
        if len(prefixed) > 1:
            raise DesignError(f"Ambiguous evidence selector: {selector}")
    raise DesignError(f"Evidence run not found: {selector}")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def diff_runs(left, right):
    metric_diff = {}
    for key in sorted(left["metrics"].keys() | right["metrics"].keys()):
        before = left["metrics"].get(key)
        after = right["metrics"].get(key)
        if before == after:
            continue
        delta = (after - before) if (_is_number(before) and _is_number(after)) else None
        metric_diff[key] = {"before": before, "after": after, "delta": delta}

    param_diff = {}
    for key in sorted(left["parameters"].keys() | right["parameters"].keys()):
        before = left["parameters"].get(key)
        after = right["parameters"].get(key)
        if before != after:
            param_diff[key] = {"before": before, "after": after}

    prov_diff = {}
    for key in sorted(left["provenance"].keys() | right["provenance"].keys()):
        before = left["provenance"].get(key)
        after = right["provenance"].get(key)
        if before != after:
            prov_diff[key] = {"before": before, "after": after}

    return {
        "left": {
            "id": left["id"],
            "digest": left["digest"],
            "classification": left["classification"],
            "status": left["status"],
        },
        "right": {
            "id": right["id"],
            "digest": right["digest"],
            "classification": right["classification"],
            "status": right["status"],
        },
        "classification_changed": left["classification"] != right["classification"],
        "status_changed": left["status"] != right["status"],
        "metrics": metric_diff,
        "parameters": param_diff,
        "provenance": prov_diff,
    }


def experiment_table(
    root,
    *,
    provider=None,
    classification=None,
    metrics=None,
    params=None,
    sort_by=None,
    baseline=None,
):
    rows = list_runs(root, provider=provider, classification=classification)
    if not rows:
        return {
            "baseline_id": None,
            "metric_columns": list(metrics or []),
            "param_columns": list(params or []),
            "runs": [],
        }
    base_run = load_run(root, baseline) if baseline else rows[-1]
    all_metrics = sorted({key for row in rows for key in row["metrics"]})
    all_params = sorted({key for row in rows for key in row["parameters"]})
    metric_cols = [key for key in metrics if key in all_metrics] if metrics else all_metrics
    param_cols = [key for key in params if key in all_params] if params else all_params

    if sort_by:
        rows = sorted(
            rows,
            key=lambda item: (
                item["metrics"].get(sort_by) is not None,
                item["metrics"].get(sort_by)
                if _is_number(item["metrics"].get(sort_by))
                else float("-inf"),
            ),
            reverse=True,
        )

    enriched = []
    for row in rows:
        deltas = {}
        for m_key in metric_cols:
            val = row["metrics"].get(m_key)
            base_val = base_run["metrics"].get(m_key)
            if _is_number(val) and _is_number(base_val) and row["digest"] != base_run["digest"]:
                deltas[m_key] = val - base_val
        enriched.append(
            {
                "id": row["id"],
                "digest": row["digest"],
                "provider": row["provider"],
                "classification": row["classification"],
                "status": row["status"],
                "commit": row["commit"],
                "fetched_at": row["fetched_at"],
                "is_baseline": row["digest"] == base_run["digest"],
                "metrics": {key: row["metrics"].get(key) for key in metric_cols},
                "metric_deltas": deltas,
                "parameters": {key: row["parameters"].get(key) for key in param_cols},
            }
        )
    return {
        "baseline_id": base_run["id"],
        "metric_columns": metric_cols,
        "param_columns": param_cols,
        "runs": enriched,
    }
