"""Focal asymmetric hub loss and 2-hop bipartite message passing architectures."""

import math

from .graph_builder import causal_subgraph


def _sigmoid(x):
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


def focal_asymmetric_loss(prob, label, is_hub_merchant, gamma=2.0, hub_fp_weight=4.5):
    p = min(1.0 - 1e-6, max(1e-6, prob))
    if label:
        return -((1.0 - p) ** gamma) * math.log(p)
    weight = hub_fp_weight if is_hub_merchant else 1.0
    return -weight * (p**gamma) * math.log(1.0 - p)


def score_transactions(enriched_txs, mode="motif-gnn"):
    scores = []
    for item in enriched_txs:
        norm = item["norm"]
        feat = item["features"]
        sub = causal_subgraph(enriched_txs, item["t"])
        merch_txs = sub["merch_to_txs"].get(item["merchant"], [])
        deg = max(1, len(merch_txs))

        # 1) Undamped sum of seed risk on the merchant (explodes on high-degree hubs)
        undamped_seed_sum = sum(tx["prior_chargeback_seed"] + 0.35 for tx in merch_txs)
        # 2) Degree-damped seed propagation + device-sharing reciprocity
        damped_seed = sum(tx["prior_chargeback_seed"] for tx in merch_txs) / math.sqrt(deg)

        if mode == "tabular":
            # 0-hop tabular velocity & amount only (cannot separate rings from hub traffic)
            logit = -1.2 + 0.65 * norm["amount"] + 0.55 * norm["raw_velocity"]
        elif mode == "pagerank":
            # Undamped 2-hop propagation: flags every transaction on a hub after 1 bad card
            logit = -1.6 + 0.45 * undamped_seed_sum + 0.40 * norm["raw_velocity"]
        elif mode == "motif-gnn":
            # Degree-damped 2-hop message passing + cyclic Motif-3 device-merchant gate
            hub_penalty = (
                0.85 if (feat["merchant_degree"] >= 4 and feat["cyclic_motif_score"] == 0) else 0.0
            )
            logit = (
                -1.45
                + 1.35 * norm["cyclic_motif_score"]
                + 1.10 * norm["shared_device_count"]
                + 0.80 * damped_seed
                + 0.30 * norm["damped_velocity"]
                - hub_penalty
            )
        else:
            raise ValueError(f"Unknown architecture mode: {mode}")

        scores.append(_sigmoid(logit))
    return scores
