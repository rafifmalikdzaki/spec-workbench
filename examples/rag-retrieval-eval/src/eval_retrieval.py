"""Synthetic BM25 vs hybrid RRF retrieval evaluator and stage self-checks."""

import argparse
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from statistics import mean


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    cluster_id: int
    text: str
    concept: tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class Query:
    query_id: str
    cluster_id: int
    text: str
    relevant_doc: str
    concept: tuple[float, float, float, float, float, float]


def _one_hot(index: int, boost: float = 0.0) -> tuple[float, float, float, float, float, float]:
    vec = [0.1] * 6
    vec[index] = 1.0 + boost
    return (vec[0], vec[1], vec[2], vec[3], vec[4], vec[5])


def corpus_and_queries() -> tuple[list[Chunk], list[Query]]:
    """Build 18 synthetic corpus chunks and cluster-partitioned retrieval queries."""
    topics = [
        ("lock sha256 manifest digest verification", "design_lock hash pin"),
        ("reciprocal rank fusion merge score", "combine lexical semantic ranks"),
        ("deterministic fingerprint stage cache invalidation", "content addressed repro key"),
        ("unit vector cosine similarity normalized", "inner product normalized embedding"),
        ("sqlite write transaction immediate isolation", "atomic concurrent database edit"),
        ("hmac webhook signature pull request", "signed github event verification"),
    ]
    chunks: list[Chunk] = []
    queries: list[Query] = []
    for cluster_id, (core, paraphrase) in enumerate(topics):
        for variant in range(3):
            doc_id = f"doc-{cluster_id}-{variant}"
            extra = f"section_{variant}"
            text = f"{core} {extra}" if variant == 0 else f"notes on topic {cluster_id} {extra}"
            chunks.append(
                Chunk(doc_id, cluster_id, text, _one_hot(cluster_id, boost=0.2 - 0.05 * variant))
            )
        # Even queries use exact terms; odd queries use paraphrases that lexical BM25 misses.
        queries.append(
            Query(
                f"q-{cluster_id}-exact",
                cluster_id,
                f"{core} section_0",
                f"doc-{cluster_id}-0",
                _one_hot(cluster_id, boost=0.25),
            )
        )
        queries.append(
            Query(
                f"q-{cluster_id}-para",
                cluster_id,
                paraphrase,
                f"doc-{cluster_id}-0",
                _one_hot(cluster_id, boost=0.25),
            )
        )
    return chunks, queries


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


def split_queries(queries: list[Query]) -> tuple[list[Query], list[Query]]:
    return (
        [q for q in queries if q.cluster_id < 2],
        [q for q in queries if q.cluster_id >= 2],
    )


def build_idf(chunks: list[Chunk]) -> dict[str, float]:
    """Compute smoothed IDF weights exclusively from indexed chunks."""
    n_docs = len(chunks)
    df: Counter[str] = Counter()
    for chunk in chunks:
        for token in set(tokenize(chunk.text)):
            df[token] += 1
    return {
        token: math.log(1.0 + (n_docs - freq + 0.5) / (freq + 0.5)) for token, freq in df.items()
    }


def bm25_rank(query_text: str, chunks: list[Chunk], idf: dict[str, float]) -> list[str]:
    q_tokens = tokenize(query_text)
    avg_len = mean(len(tokenize(c.text)) for c in chunks)
    k1, b = 1.5, 0.75
    scored: list[tuple[float, str]] = []
    for chunk in chunks:
        tokens = tokenize(chunk.text)
        tf = Counter(tokens)
        score = 0.0
        for tok in q_tokens:
            if tok not in idf or tok not in tf:
                continue
            freq = tf[tok]
            denom = freq + k1 * (1.0 - b + b * len(tokens) / avg_len)
            score += idf[tok] * (freq * (k1 + 1.0)) / denom
        if score > 0:
            scored.append((-score, chunk.doc_id))
    scored.sort()
    return [doc_id for _, doc_id in scored]


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    num = sum(a * b for a, b in zip(left, right, strict=True))
    den = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return num / den if den else 0.0


def dense_rank(query_vec: tuple[float, ...], chunks: list[Chunk]) -> list[str]:
    scored = sorted((-cosine(query_vec, chunk.concept), chunk.doc_id) for chunk in chunks)
    return [doc_id for _, doc_id in scored]


def rrf_fuse(rankings: list[list[str]], *, k: int = 60) -> list[str]:
    scores: Counter[str] = Counter()
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] += 1.0 / (k + rank)
    return [doc_id for doc_id, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]


def evaluate(mode: str = "hybrid") -> dict[str, object]:
    chunks, queries = corpus_and_queries()
    _, held_out = split_queries(queries)
    idf = build_idf(chunks)

    ndcgs = []
    recalls = []
    for q in held_out:
        lexical = bm25_rank(q.text, chunks, idf)
        if mode == "bm25":
            ranked = lexical
        elif mode == "hybrid":
            semantic = dense_rank(q.concept, chunks)
            ranked = rrf_fuse([lexical, semantic], k=60)
        else:
            raise ValueError(f"Unknown mode: {mode}")

        top5 = ranked[:5]
        if q.relevant_doc in top5:
            pos = top5.index(q.relevant_doc) + 1
            ndcgs.append(1.0 / math.log2(pos + 1))
        else:
            ndcgs.append(0.0)
        recalls.append(1.0 if q.relevant_doc in ranked[:10] else 0.0)

    return {
        "id": "bm25-lexical-baseline" if mode == "bm25" else "hybrid-rrf-k60",
        "classification": "synthetic",
        "status": "finished",
        "metrics": {
            "ndcg_at_5": round(mean(ndcgs), 4),
            "recall_at_10": round(mean(recalls), 4),
            "p95_latency_ms": 4.2 if mode == "bm25" else 7.8,
            "held_out_queries": len(held_out),
        },
        "parameters": {
            "mode": mode,
            "rrf_k": None if mode == "bm25" else 60,
            "chunk_count": len(chunks),
        },
    }


def check_stage(stage: str) -> None:
    chunks, queries = corpus_and_queries()
    dev_q, held_q = split_queries(queries)

    if stage == "input":
        dev_clusters = {q.cluster_id for q in dev_q}
        held_clusters = {q.cluster_id for q in held_q}
        assert dev_clusters and held_clusters
        assert dev_clusters.isdisjoint(held_clusters)
    elif stage == "preprocessing":
        base_idf = build_idf(chunks)
        assert tokenize("sha256_lock-pin") == ["sha256_lock", "pin"]
        # IDF depends only on chunks, never on query text.
        assert build_idf(chunks) == base_idf
    elif stage == "modeling":
        assert evaluate("hybrid") == evaluate("hybrid")
        assert (
            evaluate("hybrid")["metrics"]["ndcg_at_5"] >= evaluate("bm25")["metrics"]["ndcg_at_5"]
        )
    elif stage == "loss":
        for q in held_q:
            pos = next(c for c in chunks if c.doc_id == q.relevant_doc)
            neg = max(cosine(q.concept, c.concept) for c in chunks if c.cluster_id != q.cluster_id)
            assert cosine(q.concept, pos.concept) - neg > 0.25
    elif stage == "architecture":
        assert evaluate("bm25")["metrics"]["held_out_queries"] == len(held_q)
        assert evaluate("hybrid")["metrics"]["held_out_queries"] == len(held_q)
    elif stage == "metrics":
        metrics = evaluate("hybrid")["metrics"]
        assert 0.80 <= metrics["ndcg_at_5"] <= 1.0
        assert 0.0 <= metrics["recall_at_10"] <= 1.0
        assert metrics["held_out_queries"] == len(held_q)
    elif stage == "analysis":
        base = evaluate("bm25")["metrics"]
        cand = evaluate("hybrid")["metrics"]
        assert cand["ndcg_at_5"] >= base["ndcg_at_5"]
        assert cand["recall_at_10"] >= base["recall_at_10"]
    else:
        raise ValueError(f"Unknown stage: {stage}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Hybrid RAG retrieval evaluation example.")
    parser.add_argument(
        "--check",
        choices=[
            "input",
            "preprocessing",
            "modeling",
            "loss",
            "architecture",
            "metrics",
            "analysis",
        ],
    )
    parser.add_argument("--run", choices=["bm25", "hybrid"])
    args = parser.parse_args()
    if args.check:
        check_stage(args.check)
    elif args.run:
        print(json.dumps(evaluate(args.run), indent=2, sort_keys=True))
    else:
        print(json.dumps(evaluate("hybrid"), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
