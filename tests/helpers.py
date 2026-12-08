"""Shared test helpers: recorded-payload routing, a fake HTTP boundary, and DB seeding."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app import db
from app.sources import ecb, gdacs, gdelt, rss, treasury, usgs, who, worldbank

FIX = Path(__file__).parent / "fixtures"
UTC = timezone.utc
# Fixed "now" used by pipeline tests: just after the recorded GDELT slot 20261208050000.
NOW = datetime(2026, 12, 8, 6, 0, 0, tzinfo=UTC)
GDELT_SLOT = "20261208050000"


def fixture_bytes(name: str) -> bytes:
    return (FIX / name).read_bytes()


class Router:
    """httpx.MockTransport handler: serves recorded bodies by URL (query ignored), 404 otherwise."""

    def __init__(self, default_status: int = 404):
        self.default_status = default_status
        self.routes: dict[str, tuple] = {}
        self.requests: list[httpx.Request] = []

    def add(self, url: str, content: bytes | str = b"", status: int = 200, headers: dict | None = None,
            exc: Exception | None = None) -> "Router":
        self.routes[url] = (content, status, headers or {}, exc)
        return self

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        spec = self.routes.get(str(request.url).split("?")[0])
        if spec is None:
            return httpx.Response(self.default_status, request=request)
        content, status, headers, exc = spec
        if exc is not None:
            raise exc
        return httpx.Response(status, content=content, headers=headers, request=request)

    def hits(self, url: str) -> int:
        return sum(1 for r in self.requests if str(r.url).split("?")[0] == url)


def standard_router() -> Router:
    """Every source answers with its recorded payload; GDELT has one real slot, all others 404."""
    r = Router()
    r.add(rss.FEED_BY_KEY["fed"]["url"], fixture_bytes("fed_rss.xml"))
    r.add(rss.FEED_BY_KEY["ecb_press"]["url"], fixture_bytes("ecb_rss.xml"))
    r.add(rss.FEED_BY_KEY["boe"]["url"], fixture_bytes("boe_rss.xml"))
    r.add(rss.FEED_BY_KEY["un_news"]["url"], fixture_bytes("un_news_rss.xml"))
    r.add(usgs.URL, fixture_bytes("usgs_quakes.json"))
    r.add(gdacs.URL, fixture_bytes("gdacs_trimmed.xml"))
    r.add(who.URL, fixture_bytes("who_don.json"))
    for code, _, _ in worldbank.INDICATORS:
        r.add(worldbank.BASE.format(code=code), fixture_bytes("worldbank.json"))
    r.add(ecb.URL, fixture_bytes("ecb_data.csv"))
    r.add(treasury.URL, fixture_bytes("treasury_fiscal.json"))
    r.add(gdelt.POINTER_URL, fixture_bytes("gdelt_lastupdate.txt"))
    r.add(gdelt.slot_url(GDELT_SLOT), fixture_bytes("gdelt_export_20261208050000.zip"))
    return r


# --------------------------------------------------------------- DB seeding

def _slot_names(hour: datetime, n: int) -> list[str]:
    return [(hour + timedelta(minutes=15 * i)).strftime("%Y%m%d%H%M%S") for i in range(n)]


def seed_gdelt_hours(target: str, baseline: list, *, partial_offsets=(), observed: int = 0, n_domains: int = 0,
                     country: str = "NGA", quad: int = 4, tone: float = -2.0, partial_count: int = 500,
                     target_tone: float | None = None) -> None:
    """Write a synthetic hourly GDELT series straight into the tables.

    `baseline` lists distinct-article counts for the complete hours before `target`, oldest first;
    None means "complete hour with no rows for this series". `partial_offsets` are hour offsets
    (1 = the hour just before target) that have only 3 of 4 slots stored, carrying `partial_count` rows.
    The target hour has all 4 slots, `observed` articles and `n_domains` stored documents/domains.
    """
    t0 = datetime.strptime(target, "%Y-%m-%dT%H").replace(tzinfo=UTC)
    offsets: list[int] = []
    k = 1
    while len(offsets) < len(baseline):
        if k not in partial_offsets:
            offsets.append(k)
        k += 1
    pairs = list(zip(offsets, reversed(baseline)))  # newest first
    fetched = "2026-12-08T05:30:00Z"

    def agg(c, hour: datetime, count: int, mean_tone: float):
        c.execute("INSERT INTO gdelt_agg(bucket,country,quad,n_events,n_mentions,n_urls,tone_sum,goldstein_sum) "
                  "VALUES (?,?,?,?,?,?,?,0)",
                  (hour.strftime("%Y-%m-%dT%H"), country, quad, 2 * count, count, count, mean_tone * 2 * count))

    with db.write_tx() as c:
        for off, count in pairs:
            hour = t0 - timedelta(hours=off)
            for s in _slot_names(hour, 4):
                c.execute("INSERT INTO gdelt_slots(slot,status,rows,fetched_at) VALUES (?,?,?,?)", (s, "ok", 1, fetched))
            if count:
                agg(c, hour, count, tone)
        for off in partial_offsets:
            hour = t0 - timedelta(hours=off)
            for s in _slot_names(hour, 3):
                c.execute("INSERT INTO gdelt_slots(slot,status,rows,fetched_at) VALUES (?,?,?,?)", (s, "ok", 1, fetched))
            agg(c, hour, partial_count, tone)
        for s in _slot_names(t0, 4):
            c.execute("INSERT INTO gdelt_slots(slot,status,rows,fetched_at) VALUES (?,?,?,?)", (s, "ok", 1, fetched))
        if observed:
            agg(c, t0, observed, tone if target_tone is None else target_tone)
        bucket = target
        for i in range(n_domains):
            dom = f"site{i}.example.org"
            url = f"https://{dom}/news/{country.lower()}-clashes-report-{i}"
            cur = c.execute(
                "INSERT INTO documents(source_key,url,canon_url,domain,title,title_derived,summary,published_at,"
                "fetched_at,countries_json,tone) VALUES ('gdelt',?,?,?,?,1,NULL,?,?,?,?)",
                (url, f"https://{dom}/news/{country.lower()}-clashes-report-{i}", dom,
                 f"{country} clashes report {i}", (t0 + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 fetched, json.dumps([country]), tone))
            c.execute("INSERT INTO gdelt_hour_domains(bucket,country,quad,domain) VALUES (?,?,?,?)",
                      (bucket, country, quad, dom))
            c.execute("INSERT INTO gdelt_doc_hits(doc_id,bucket,country,quad,n_mentions) VALUES (?,?,?,?,?)",
                      (cur.lastrowid, bucket, country, quad, 10 - i))


def count_items_newer_than(fixture: str, now: datetime, days: int) -> int:
    """Count RSS items whose pubDate is within `days` of `now`, using only the stdlib (independent of the app)."""
    import re
    from email.utils import parsedate_to_datetime

    raw = fixture_bytes(fixture).decode("utf-8-sig")
    n = 0
    for block in re.findall(r"<item[ >].*?</item>", raw, re.S):
        pub = re.search(r"<pubDate>(?:<!\[CDATA\[)?\s*([^<\]]+?)\s*(?:\]\]>)?</pubDate>", block).group(1)
        pub = re.sub(r"\s+(Z|UT)$", " +0000", pub)
        if now - parsedate_to_datetime(pub) <= timedelta(days=days):
            n += 1
    return n
