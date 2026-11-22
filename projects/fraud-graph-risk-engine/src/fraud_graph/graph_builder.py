"""Connected-cluster transaction generator and causal temporal subgraph builder."""

TRAIN_CLUSTERS = ("C0", "C1", "C2", "C3")
EVAL_CLUSTERS = ("C4", "C5", "C6", "C7")


def _cluster_transactions(cluster_id, base_time):
    txs = []
    # 1) Coordinated 3-account collusion ring sharing a device and a rapid cash-out merchant
    #    with low smurfing amounts that evade 0-hop amount/velocity rules.
    ring_accounts = [f"{cluster_id}_mule_{i}" for i in range(3)]
    ring_device = f"{cluster_id}_ring_shared_dev"
    ring_merchant = f"{cluster_id}_cashout_merch"
    for idx in range(3):
        txs.append(
            {
                "tx_id": f"{cluster_id}_ring_tx_{idx}",
                "cluster": cluster_id,
                "t": base_time + 10 + idx,
                "account": ring_accounts[idx],
                "device": ring_device,
                "merchant": ring_merchant,
                "amount": 95.0 + idx * 8.0,
                "prior_chargeback_seed": 1.0,
                "is_ring_fraud": True,
                "is_hub_merchant": False,
            }
        )

    # 2) High-degree legitimate retail hub merchant (8 distinct accounts, unique devices,
    #    higher ticket sizes, and 2 chargeback seeds arriving after degree >= 6).
    hub_merchant = f"{cluster_id}_retail_hub"
    for idx in range(8):
        is_isolated_seed = idx in (5, 6)
        txs.append(
            {
                "tx_id": f"{cluster_id}_hub_tx_{idx}",
                "cluster": cluster_id,
                "t": base_time + idx,
                "account": f"{cluster_id}_cust_{idx}",
                "device": f"{cluster_id}_cust_dev_{idx}",
                "merchant": hub_merchant,
                "amount": 165.0 + idx * 14.0,
                "prior_chargeback_seed": 1.0 if is_isolated_seed else 0.0,
                "is_ring_fraud": False,
                "is_hub_merchant": True,
            }
        )

    # 3) Normal low-degree boutique merchants
    for idx in range(4):
        txs.append(
            {
                "tx_id": f"{cluster_id}_norm_tx_{idx}",
                "cluster": cluster_id,
                "t": base_time + 4 + idx * 4,
                "account": f"{cluster_id}_ regular_{idx}",
                "device": f"{cluster_id}_reg_dev_{idx}",
                "merchant": f"{cluster_id}_shop_{idx // 2}",
                "amount": 45.0 + idx * 25.0,
                "prior_chargeback_seed": 0.0,
                "is_ring_fraud": False,
                "is_hub_merchant": False,
            }
        )
    return sorted(txs, key=lambda item: (item["t"], item["tx_id"]))


def build_dataset():
    train_txs = []
    for idx, cid in enumerate(TRAIN_CLUSTERS):
        train_txs.extend(_cluster_transactions(cid, base_time=idx * 100))
    eval_txs = []
    for idx, cid in enumerate(EVAL_CLUSTERS):
        eval_txs.extend(_cluster_transactions(cid, base_time=1000 + idx * 100))
    return train_txs, eval_txs


def causal_subgraph(txs, max_time):
    """Return only transactions at or before max_time (strictly causal horizon)."""
    valid = [tx for tx in txs if tx["t"] <= max_time]
    acct_to_devs = {}
    dev_to_accts = {}
    merch_to_txs = {}
    acct_to_txs = {}
    for tx in valid:
        acct = tx["account"]
        dev = tx["device"]
        merch = tx["merchant"]
        acct_to_devs.setdefault(acct, set()).add(dev)
        dev_to_accts.setdefault(dev, set()).add(acct)
        merch_to_txs.setdefault(merch, []).append(tx)
        acct_to_txs.setdefault(acct, []).append(tx)
    return {
        "txs": valid,
        "acct_to_devs": acct_to_devs,
        "dev_to_accts": dev_to_accts,
        "merch_to_txs": merch_to_txs,
        "acct_to_txs": acct_to_txs,
    }
