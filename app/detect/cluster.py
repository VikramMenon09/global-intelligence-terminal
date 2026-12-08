"""TF-IDF leader clustering. Pure functions, no I/O.

TF-IDF over title + summary tokens (lower-cased, stopwords removed, length >= 3),
`idf = ln((N + 1) / (df + 1)) + 1`, L2-normalised. Documents are processed oldest
first; each joins the existing cluster whose centroid has the highest cosine
similarity if that is >= `threshold` and the cluster's last document is within
`window_hours`; otherwise it starts a new cluster. A cluster qualifies as an
event with >= `min_docs` documents from >= `min_domains` distinct domains.
Deterministic for a given input (ties go to the lowest cluster index).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from .text import tokenize


def _vectors(docs: list[dict]) -> list[dict[str, float]]:
    token_lists = [tokenize((d.get("title") or "") + " " + (d.get("summary") or "")) for d in docs]
    n = len(docs)
    df: Counter = Counter()
    for toks in token_lists:
        df.update(set(toks))
    vecs: list[dict[str, float]] = []
    for toks in token_lists:
        tf = Counter(toks)
        v = {t: c * (math.log((n + 1) / (df[t] + 1)) + 1.0) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values()))
        vecs.append({t: x / norm for t, x in v.items()} if norm else {})
    return vecs


def cluster_documents(
    docs: list[dict],
    threshold: float = 0.30,
    window_hours: float = 72.0,
    min_docs: int = 2,
    min_domains: int = 2,
) -> list[dict]:
    """docs: dicts with `id`, `title`, `summary`, `domain`, `ts` (epoch s), `title_derived`.

    Returns qualifying clusters, each:
    {"doc_ids": [ids oldest first], "domains": sorted list, "representative_id": id,
     "first_ts": float, "last_ts": float}
    """
    window = window_hours * 3600.0
    order = sorted(range(len(docs)), key=lambda i: (docs[i]["ts"], docs[i]["id"]))
    docs = [docs[i] for i in order]
    vecs = _vectors(docs)

    clusters: list[dict] = []
    postings: dict[str, set[int]] = defaultdict(set)
    for i, (doc, vec) in enumerate(zip(docs, vecs)):
        dots: dict[int, float] = defaultdict(float)
        for term, w in vec.items():
            for ci in postings.get(term, ()):
                dots[ci] += w * clusters[ci]["sum"][term]
        best, best_sim = None, -1.0
        for ci in sorted(dots):
            c = clusters[ci]
            if doc["ts"] - c["last_ts"] > window:
                continue
            sim = dots[ci] / math.sqrt(c["norm2"]) if c["norm2"] > 0 else 0.0
            if sim > best_sim:
                best, best_sim = ci, sim
        if best is not None and best_sim >= threshold:
            c = clusters[best]
            c["norm2"] += 2.0 * dots[best] + 1.0  # |s + v|^2 with |v| = 1
            for term, w in vec.items():
                c["sum"][term] = c["sum"].get(term, 0.0) + w
                postings[term].add(best)
            c["members"].append(i)
            c["last_ts"] = max(c["last_ts"], doc["ts"])
        else:
            ci = len(clusters)
            clusters.append({"sum": dict(vec), "norm2": 1.0 if vec else 0.0, "members": [i],
                             "last_ts": doc["ts"], "first_ts": doc["ts"]})
            for term in vec:
                postings[term].add(ci)

    out: list[dict] = []
    for c in clusters:
        members = c["members"]
        domains = {docs[i]["domain"] for i in members}
        if len(members) < min_docs or len(domains) < min_domains:
            continue
        norm = math.sqrt(c["norm2"]) or 1.0

        def rank(i: int):
            sim = sum(w * c["sum"].get(t, 0.0) for t, w in vecs[i].items()) / norm
            return (1 if docs[i].get("title_derived") else 0, -round(sim, 9), docs[i]["id"])

        rep = min(members, key=rank)
        out.append({
            "doc_ids": [docs[i]["id"] for i in members],
            "domains": sorted(domains),
            "representative_id": docs[rep]["id"],
            "first_ts": c["first_ts"],
            "last_ts": c["last_ts"],
        })
    return out
