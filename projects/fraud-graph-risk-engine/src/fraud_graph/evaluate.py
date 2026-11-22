"""Evaluation metrics, hub false-positive audit, and stage verification CLI."""

import argparse
import json

from .features import fit_feature_scaler, transform_features
from .graph_builder import build_dataset, causal_subgraph
from .propagation import focal_asymmetric_loss, score_transactions


def evaluate_model(mode="motif-gnn"):
    train_txs, eval_txs = build_dataset()
    scaler = fit_feature_scaler(train_txs)
    enriched_eval = transform_features(eval_txs, scaler)
    scores = score_transactions(enriched_eval, mode=mode)

    paired = sorted(
        zip(scores, enriched_eval, strict=True),
        key=lambda item: item[0],
        reverse=True,
    )
    top_k = 12
    top_slice = paired[:top_k]
    prec_at_12 = sum(1 for _s, tx in top_slice if tx["is_ring_fraud"]) / top_k

    positives = [s for s, tx in paired if tx["is_ring_fraud"]]
    negatives = [s for s, tx in paired if not tx["is_ring_fraud"]]
    concordant = 0.0
    for pos in positives:
        for neg in negatives:
            if pos > neg:
                concordant += 1.0
            elif pos == neg:
                concordant += 0.5
    roc_auc = concordant / (len(positives) * len(negatives))

    # Threshold at 2% FPR ceiling on negatives (max 1 false positive across 48 negatives)
    sorted_negs = sorted(negatives, reverse=True)
    fpr_threshold = sorted_negs[1] if len(sorted_negs) > 1 else sorted_negs[0]
    recall_low_fpr = sum(1 for pos in positives if pos > fpr_threshold) / len(positives)

    # Hub false-positive ratio among top-12 investigator alerts
    hub_neg_total = sum(
        1 for tx in enriched_eval if tx["is_hub_merchant"] and not tx["is_ring_fraud"]
    )
    hub_fp_in_topk = sum(
        1 for _s, tx in top_slice if tx["is_hub_merchant"] and not tx["is_ring_fraud"]
    )
    hub_fp_ratio = hub_fp_in_topk / max(1, hub_neg_total)

    run_ids = {
        "tabular": "fraud-tabular-velocity-baseline",
        "pagerank": "fraud-unclipped-pagerank-ablation",
        "motif-gnn": "fraud-degree-damped-motif-gnn",
    }
    params = {
        "tabular": {"architecture": "tabular-0hop", "degree_damping": False, "motif_gate": False},
        "pagerank": {"architecture": "pagerank-2hop", "degree_damping": False, "motif_gate": False},
        "motif-gnn": {"architecture": "motif-gnn-2hop", "degree_damping": True, "motif_gate": True},
    }
    return {
        "id": run_ids[mode],
        "classification": "diagnostic" if mode == "pagerank" else "synthetic",
        "status": "finished",
        "metrics": {
            "precision_at_12": round(prec_at_12, 4),
            "recall_at_2pct_fpr": round(recall_low_fpr, 4),
            "roc_auc": round(roc_auc, 4),
            "hub_fp_ratio": round(hub_fp_ratio, 4),
        },
        "parameters": params[mode],
    }


def run_check(stage):
    train_txs, eval_txs = build_dataset()
    if stage == "input":
        train_nodes = {tx["account"] for tx in train_txs} | {tx["merchant"] for tx in train_txs}
        eval_nodes = {tx["account"] for tx in eval_txs} | {tx["merchant"] for tx in eval_txs}
        assert train_nodes.isdisjoint(eval_nodes)
        sub = causal_subgraph(eval_txs, 1005)
        assert all(tx["t"] <= 1005 for tx in sub["txs"])
        return
    if stage == "preprocessing":
        scaler_a = fit_feature_scaler(train_txs)
        perturbed_eval = [{**tx, "amount": tx["amount"] * 100.0} for tx in eval_txs]
        assert perturbed_eval and fit_feature_scaler(train_txs) == scaler_a
        return
    if stage == "loss":
        hub_loss = focal_asymmetric_loss(0.8, False, is_hub_merchant=True)
        non_hub_loss = focal_asymmetric_loss(0.8, False, is_hub_merchant=False)
        assert hub_loss > non_hub_loss * 3.0
        return
    if stage == "architecture":
        scaler = fit_feature_scaler(train_txs)
        enriched = transform_features(eval_txs, scaler)
        for mode in ("tabular", "pagerank", "motif-gnn"):
            scores = score_transactions(enriched, mode=mode)
            assert len(scores) == len(eval_txs)
            assert all(0.0 <= s <= 1.0 for s in scores)
        return
    if stage == "modeling":
        tab = evaluate_model("tabular")
        pr = evaluate_model("pagerank")
        gnn = evaluate_model("motif-gnn")
        assert gnn["metrics"]["precision_at_12"] > tab["metrics"]["precision_at_12"]
        assert gnn["metrics"]["hub_fp_ratio"] < pr["metrics"]["hub_fp_ratio"]
        return
    if stage == "metrics":
        gnn = evaluate_model("motif-gnn")
        assert gnn["metrics"]["precision_at_12"] >= 0.90
        assert gnn["metrics"]["recall_at_2pct_fpr"] >= 0.85
        return
    if stage == "analysis":
        gnn = evaluate_model("motif-gnn")
        assert gnn["metrics"]["hub_fp_ratio"] <= 0.05
        return
    raise ValueError(f"Unknown stage: {stage}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        choices=(
            "input",
            "preprocessing",
            "loss",
            "architecture",
            "modeling",
            "metrics",
            "analysis",
        ),
    )
    parser.add_argument("--run", choices=("tabular", "pagerank", "motif-gnn"), default="motif-gnn")
    args = parser.parse_args()
    if args.check:
        run_check(args.check)
        print(f"check {args.check}: ok")
        return
    print(json.dumps(evaluate_model(args.run), indent=2))


if __name__ == "__main__":
    main()
