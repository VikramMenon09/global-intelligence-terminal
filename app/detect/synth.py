"""Templated synthesis with per-sentence citations. Pure functions, no I/O.

Each sentence is {"text": str, "cites": [n, ...]} where `n` is the 1-based index
into the documents list passed in. A sentence that does not cite at least one
valid document is dropped, so every statement shown to a reader is tied to a
stored source. The numbers in the sentences are computed, not generated.
"""
from __future__ import annotations

from .anomaly import QUAD_LABEL

METHOD = "computed-template"


def _quote(title: str, limit: int = 110) -> str:
    title = " ".join((title or "").split())
    if len(title) > limit:
        title = title[: limit - 1].rstrip() + "…"
    return f"“{title}”"


def _fmt(x: float | None, digits: int = 1) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def _bucket_human(bucket: str) -> str:
    # "2026-12-08T04" -> "2026-12-08 04:00"
    return bucket.replace("T", " ") + ":00" if "T" in bucket else bucket


def _valid(sentences: list[dict], n_docs: int) -> list[dict]:
    out = []
    for s in sentences:
        cites = sorted({c for c in s.get("cites", []) if isinstance(c, int) and 1 <= c <= n_docs})
        if cites and s.get("text"):
            out.append({"text": s["text"], "cites": cites})
    return out


def synthesize(event: dict, docs: list[dict]) -> list[dict]:
    """Build the sentence list for an event.

    event: kind ('anomaly'|'cluster'|'alert'), plus kind-specific fields:
      anomaly: country_name, quad, bucket, observed, baseline_median, baseline_n,
               volume_z, tone_z, mean_tone, tone_median
      cluster: (none required)
      alert:   source_name, facts (list of short strings)
    docs: list of dicts with title, domain, summary, published_at, title_derived
          (position i is citation number i + 1).
    """
    kind = event.get("kind")
    n = len(docs)
    if n == 0:
        return []
    domains = []
    for d in docs:
        if d.get("domain") not in domains:
            domains.append(d.get("domain"))
    sents: list[dict] = []
    all_cites = list(range(1, min(n, 3) + 1))

    if kind == "anomaly":
        label = QUAD_LABEL.get(event.get("quad"), "Event").lower()
        where = event.get("country_name", "this country")
        nd = event.get("n_domains_hour")
        dom_txt = f" from {nd} distinct domains" if nd else ""
        sents.append({
            "text": (
                f"GDELT's hourly aggregate counts {event['observed']} distinct articles{dom_txt} with {label} events "
                f"located in {where} in the hour starting {_bucket_human(event['bucket'])} UTC, against a median of "
                f"{_fmt(event['baseline_median'])} per hour over the previous {event['baseline_n']} hours "
                f"(volume z = {_fmt(event['volume_z'])}). The documents cited here are a stored sample of the "
                f"counted articles, not the full count."
            ),
            "cites": all_cites,
        })
        if event.get("mean_tone") is not None and event.get("tone_median") is not None:
            sents.append({
                "text": (
                    f"Average tone of the coded events was {_fmt(event['mean_tone'])}, against a baseline median of "
                    f"{_fmt(event['tone_median'])} (tone z = {_fmt(event.get('tone_z'))}); negative values are more negative coverage."
                ),
                "cites": [1],
            })
        parts = [f"{_quote(docs[0]['title'])} ({docs[0]['domain']})"]
        if n > 1:
            parts.append(f"{_quote(docs[1]['title'])} ({docs[1]['domain']})")
        sents.append({
            "text": (
                f"{n} of those articles are stored here, from {len(domains)} domains, including "
                + " and ".join(parts)
                + "."
            ),
            "cites": [1] + ([2] if n > 1 else []),
        })
        if any(d.get("title_derived") for d in docs):
            sents.append({
                "text": "GDELT supplies no headlines, so article titles shown here are derived from URL text and are estimates.",
                "cites": [1],
            })

    elif kind == "cluster":
        sents.append({
            "text": f"{n} articles from {len(domains)} distinct domains report overlapping content.",
            "cites": all_cites,
        })
        first, last = docs[0], docs[-1]
        sents.append({
            "text": f"Earliest in the group: {_quote(first['title'])} ({first['domain']}, {first.get('published_at', '')}).",
            "cites": [1],
        })
        if n > 1:
            sents.append({
                "text": f"Most recent: {_quote(last['title'])} ({last['domain']}, {last.get('published_at', '')}).",
                "cites": [n],
            })
        if any(d.get("title_derived") for d in docs):
            sents.append({
                "text": "Some titles are derived from URL text and are estimates.",
                "cites": [i + 1 for i, d in enumerate(docs) if d.get("title_derived")][:2],
            })

    elif kind == "alert":
        src = event.get("source_name", "the source")
        d = docs[0]
        sents.append({"text": f"{src} published: {_quote(d['title'])}.", "cites": [1]})
        for fact in event.get("facts", []):
            sents.append({"text": fact.rstrip(".") + ".", "cites": [1]})
        summ = " ".join((d.get("summary") or "").split())
        if summ:
            if len(summ) > 280:
                summ = summ[:279].rstrip() + "…"
            sents.append({"text": f"Summary from the source: {summ}", "cites": [1]})

    return _valid(sents, n)
