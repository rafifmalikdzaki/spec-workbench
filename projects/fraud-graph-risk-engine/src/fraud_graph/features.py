"""Causal degree-damped velocity and cyclic motif feature extraction."""

import math

from .graph_builder import causal_subgraph


def extract_raw_features(txs):
    rows = []
    for tx in txs:
        sub = causal_subgraph(txs, tx["t"])
        merch_txs = sub["merch_to_txs"].get(tx["merchant"], [])
        merch_degree = len(merch_txs)
        recent_velocity = sum(1 for item in merch_txs if tx["t"] - item["t"] <= 6)

        # Count distinct accounts sharing a device with accounts that transacted at this merchant
        merch_accounts = {item["account"] for item in merch_txs}
        shared_dev_accounts = set()
        for acct in merch_accounts:
            for dev in sub["acct_to_devs"].get(acct, ()):
                for peer_acct in sub["dev_to_accts"].get(dev, ()):
                    if peer_acct != acct:
                        shared_dev_accounts.add(peer_acct)

        # Cyclic Motif-3 count: peer accounts sharing both a device and the same merchant
        cyclic_peers = len(shared_dev_accounts & merch_accounts)
        damping = 1.0 / math.sqrt(1.0 + merch_degree)
        rows.append(
            {
                "tx_id": tx["tx_id"],
                "amount": tx["amount"],
                "raw_velocity": float(recent_velocity),
                "damped_velocity": recent_velocity * damping,
                "shared_device_count": float(len(shared_dev_accounts)),
                "cyclic_motif_score": cyclic_peers * damping,
                "merchant_degree": merch_degree,
            }
        )
    return rows


def fit_feature_scaler(train_txs):
    raw = extract_raw_features(train_txs)
    keys = (
        "amount",
        "raw_velocity",
        "damped_velocity",
        "shared_device_count",
        "cyclic_motif_score",
    )
    means = {}
    stds = {}
    n = len(raw)
    for key in keys:
        vals = [row[key] for row in raw]
        mu = sum(vals) / n
        var = sum((x - mu) ** 2 for x in vals) / n
        means[key] = round(mu, 6)
        stds[key] = round(math.sqrt(var) if var > 1e-12 else 1.0, 6)
    return {"means": means, "stds": stds}


def transform_features(txs, scaler):
    raw = extract_raw_features(txs)
    means = scaler["means"]
    stds = scaler["stds"]
    normalized = []
    for tx, feat in zip(txs, raw, strict=True):
        norm = {key: (feat[key] - means[key]) / stds[key] for key in means}
        normalized.append({**tx, "features": feat, "norm": norm})
    return normalized
