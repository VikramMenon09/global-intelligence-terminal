"""Optional model-written summary. Inert unless ANTHROPIC_API_KEY is set and the setting is on.

`build_prompt` and `parse_response` are pure. `generate` is the only function
that touches the network, and it returns None immediately without a key.
The model sees only the event's stored sources and returns a JSON array of {text, cites};
any sentence without a valid cite is discarded. Never replaces the computed synthesis.
NOT exercised in development: no API key was available.
"""
from __future__ import annotations

import json
import re

_CITE_RE = re.compile(r"\[(\d+)\]")
_CITE_GROUP_RE = re.compile(r"((?:\[\d+\]\s*)+)")

SYSTEM = (
    "You summarise news sources for an analyst. Use ONLY the numbered sources provided. "
    "Reply with a JSON array of 2 to 4 objects, nothing else. Each object has \"text\" (one short sentence) "
    "and \"cites\" (an array of the source numbers that sentence is based on, for example [1,3]). "
    "Do not add facts that are not in the sources. If the sources are thin, write less."
)


def build_prompt(event_title: str, docs: list[dict]) -> str:
    lines = [f"Event: {event_title}", "", "Sources:"]
    for i, d in enumerate(docs, 1):
        summ = " ".join((d.get("summary") or "").split())[:400]
        lines.append(f"[{i}] {d.get('title','')} ({d.get('domain','')}, {d.get('published_at','')}) {summ}".rstrip())
    return "\n".join(lines)


def _valid_cites(raw, n_docs: int) -> list[int]:
    if not isinstance(raw, list):
        return []
    return sorted({c for c in raw if isinstance(c, int) and not isinstance(c, bool) and 1 <= c <= n_docs})


def _parse_json(text: str, n_docs: int) -> list[dict] | None:
    """Strict path: a JSON array of {"text", "cites"}. None when the reply is not such an array."""
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t).strip()
    lo, hi = t.find("["), t.rfind("]")
    if lo == -1 or hi <= lo:
        return None
    try:
        data = json.loads(t[lo:hi + 1])
    except ValueError:
        return None
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        return None
    out = []
    for item in data:
        text_v, cites = item.get("text"), _valid_cites(item.get("cites"), n_docs)
        if isinstance(text_v, str) and text_v.strip() and cites:
            out.append({"text": text_v.strip(), "cites": cites})
    return out


def _parse_markers(text: str, n_docs: int) -> list[dict]:
    """Tolerant fallback: attribute each run of [n] markers to the sentence it FOLLOWS."""
    pieces = _CITE_GROUP_RE.split(text or "")
    out = []
    for i in range(1, len(pieces), 2):
        cites = sorted({int(c) for c in _CITE_RE.findall(pieces[i]) if 1 <= int(c) <= n_docs})
        before = re.sub(r"^[\s.!?]+", "", pieces[i - 1])
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", before.strip()) if s.strip()]
        if not cites or not sentences:
            continue
        sent = sentences[-1].strip()
        if sent[-1] not in ".!?":
            sent += "."
        out.append({"text": sent, "cites": cites})
    return out


def parse_response(text: str, n_docs: int) -> list[dict]:
    """Sentences with at least one valid citation. JSON array first; marker fallback otherwise."""
    parsed = _parse_json(text, n_docs)
    if parsed is not None:
        return parsed
    return _parse_markers(text, n_docs)


def generate(http, api_key: str | None, model: str, event_title: str, docs: list[dict]) -> dict | None:
    """Call the Anthropic Messages API. Returns {"sentences": [...], "model": model} or None."""
    if not api_key or not docs:
        return None
    body = {
        "model": model,
        "max_tokens": 400,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": build_prompt(event_title, docs)}],
    }

    def handler(resp):
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        return text, 1

    status, text = http.fetch(
        "anthropic",
        "https://api.anthropic.com/v1/messages",
        method="POST",
        content=json.dumps(body),
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        handler=handler,
        log=False,
    )
    if status != 200 or not text:
        return None
    sentences = parse_response(text, len(docs))
    return {"sentences": sentences, "model": model} if sentences else None
