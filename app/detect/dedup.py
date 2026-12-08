"""Exact and near-duplicate detection. Pure functions, no I/O.

`canonical_url` (re-exported from text) handles exact duplicates.
Near-duplicates: Jaccard similarity of title token sets >= 0.8 and published
within 48 hours; the later document gets `dup_of` = the earliest matching
document. Titles with fewer than 3 tokens are never matched (too little
signal: a bare domain name is not a title).
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from .text import canonical_url, tokenize  # noqa: F401  (canonical_url re-exported)

MIN_TOKENS = 3


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


def find_near_duplicates(docs: list[dict], threshold: float = 0.8, window_hours: float = 48.0) -> dict[int, int]:
    """docs: dicts with `id`, `title`, `ts` (epoch seconds). Returns {later_id: earlier_id}.

    Uses prefix filtering over a global rare-first token order, which is exact for
    the Jaccard threshold (no true pair is missed) but avoids comparing every pair.
    """
    window = window_hours * 3600.0
    items = []
    for d in docs:
        toks = set(tokenize(d.get("title")))
        items.append((d["ts"], d["id"], toks))
    items.sort(key=lambda x: (x[0], x[1]))

    freq: Counter = Counter()
    for _, _, toks in items:
        freq.update(toks)

    dup_of: dict[int, int] = {}
    index: dict[str, list[int]] = defaultdict(list)  # token -> positions in `items`
    for pos, (ts, did, toks) in enumerate(items):
        if len(toks) < MIN_TOKENS:
            continue
        ordered = sorted(toks, key=lambda t: (freq[t], t))
        prefix_len = len(ordered) - math.ceil(threshold * len(ordered)) + 1
        prefix = ordered[:prefix_len]
        match: int | None = None
        seen: set[int] = set()
        for tok in prefix:
            for cpos in index.get(tok, ()):
                if cpos in seen:
                    continue
                seen.add(cpos)
                cts, cid, ctoks = items[cpos]
                if ts - cts > window:
                    continue
                if jaccard(toks, ctoks) >= threshold:
                    if match is None or (cts, cid) < (items[match][0], items[match][1]):
                        match = cpos
        if match is not None:
            dup_of[did] = items[match][1]
        else:
            for tok in prefix:
                index[tok].append(pos)
    return dup_of
