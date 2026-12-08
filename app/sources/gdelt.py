"""GDELT Events 2.0: slot arithmetic, export parsing and aggregation.

Parsing and aggregation are pure functions; `fetch_slot` does the download.
Files are published every 15 minutes (minute 00/15/30/45 UTC) as
`{YYYYMMDDHHMMSS}.export.CSV.zip` containing one tab-separated file with 61 columns
and no header. A 404 means "not published yet": it is not an error and is retried
on the next cycle.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from ..detect.countries import fips_to_iso3
from ..detect.text import is_valid_url

BASE = "https://data.gdeltproject.org/gdeltv2"
POINTER_URL = f"{BASE}/lastupdate.txt"
SLOT_MINUTES = 15
N_COLS = 61
MAX_UNZIPPED_BYTES = 50 * 1024 * 1024
TOP_URLS_PER_GROUP = 3  # documents kept per (country, quad) per slot; aggregates always use every row

# 0-based column indexes
C_EVENT_ID, C_EVENT_CODE, C_QUAD, C_GOLDSTEIN, C_MENTIONS, C_TONE = 0, 26, 29, 30, 31, 34
C_GEO_COUNTRY, C_LAT, C_LON, C_DATEADDED, C_URL = 53, 56, 57, 59, 60

csv.field_size_limit(10_000_000)


class Row(NamedTuple):
    event_id: str
    iso3: str
    quad: int
    mentions: int
    tone: float
    goldstein: float
    url: str
    lat: float | None
    lon: float | None
    dateadded: str


def slot_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")


def parse_slot(slot: str) -> datetime:
    return datetime.strptime(slot, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)


def floor_slot(now: datetime) -> datetime:
    now = now.astimezone(timezone.utc)
    return now.replace(minute=now.minute - now.minute % SLOT_MINUTES, second=0, microsecond=0)


def candidate_slots(now: datetime, hours: int) -> list[str]:
    """Slots from the clock, newest first, covering the last `hours` hours."""
    newest = floor_slot(now)
    return [slot_str(newest - timedelta(minutes=SLOT_MINUTES * i)) for i in range(hours * 60 // SLOT_MINUTES)]


def bucket_of(slot: str) -> str:
    """UTC hour bucket `YYYY-MM-DDTHH` of a slot."""
    dt = parse_slot(slot)
    return dt.strftime("%Y-%m-%dT%H")


def slots_in_bucket(bucket: str) -> list[str]:
    start = datetime.strptime(bucket, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
    return [slot_str(start + timedelta(minutes=SLOT_MINUTES * i)) for i in range(4)]


def pointer_slot(text: str) -> str | None:
    """Slot named by the export line of lastupdate.txt (third field of the first line)."""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and ".export." in parts[2]:
            m = re.search(r"/(\d{14})\.export\.", parts[2])
            return m.group(1) if m else None
    return None


def _f(s: str) -> float | None:
    try:
        return float(s) if s != "" else None
    except ValueError:
        return None


def parse_export(text: str) -> tuple[list[Row], dict]:
    """Parse export rows. Rows without a (known) country, quad 1-4 or http(s) URL are skipped.

    Returns (rows, stats) with stats = {rows_total, skipped_no_country, skipped_other, unknown_fips: {code: n}}.
    """
    rows: list[Row] = []
    unknown: Counter = Counter()
    stats = {"rows_total": 0, "skipped_no_country": 0, "skipped_other": 0, "skipped_bad_url": 0}
    reader = csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
    for rec in reader:
        stats["rows_total"] += 1
        if len(rec) < N_COLS:
            stats["skipped_other"] += 1
            continue
        fips = rec[C_GEO_COUNTRY].strip()
        if not fips:
            stats["skipped_no_country"] += 1
            continue
        iso3 = fips_to_iso3(fips)
        if iso3 is None:
            unknown[fips] += 1
            continue
        try:
            quad = int(rec[C_QUAD])
        except ValueError:
            stats["skipped_other"] += 1
            continue
        url = rec[C_URL].strip()
        if quad not in (1, 2, 3, 4):
            stats["skipped_other"] += 1
            continue
        if not is_valid_url(url):
            stats["skipped_bad_url"] += 1
            continue
        try:
            mentions = int(float(rec[C_MENTIONS] or 0))
        except ValueError:
            mentions = 0
        rows.append(Row(rec[C_EVENT_ID], iso3, quad, mentions, _f(rec[C_TONE]) or 0.0,
                        _f(rec[C_GOLDSTEIN]) or 0.0, url, _f(rec[C_LAT]), _f(rec[C_LON]), rec[C_DATEADDED]))
    stats["unknown_fips"] = dict(unknown)
    return rows, stats


def aggregate(rows: list[Row]) -> tuple[dict, dict, dict]:
    """Aggregate parsed rows.

    Returns (aggs, groups, docs):
      aggs[(iso3, quad)]   = {n_events, n_mentions, n_urls, tone_sum, goldstein_sum}
      groups[(iso3, quad)] = [(url, mentions), ...] top TOP_URLS_PER_GROUP by mentions
      docs[url]            = {countries, tone, lat, lon, dateadded, mentions}
    """
    aggs: dict = {}
    url_mentions: dict = defaultdict(lambda: defaultdict(int))
    docs: dict = {}
    for r in rows:
        a = aggs.setdefault((r.iso3, r.quad), {"n_events": 0, "n_mentions": 0, "n_urls": 0,
                                               "tone_sum": 0.0, "goldstein_sum": 0.0})
        a["n_events"] += 1
        a["n_mentions"] += r.mentions
        a["tone_sum"] += r.tone
        a["goldstein_sum"] += r.goldstein
        url_mentions[(r.iso3, r.quad)][r.url] += r.mentions
        d = docs.setdefault(r.url, {"countries": [], "tone_sum": 0.0, "n": 0, "lat": None, "lon": None,
                                    "dateadded": r.dateadded, "mentions": 0})
        if r.iso3 not in d["countries"]:
            d["countries"].append(r.iso3)
        d["tone_sum"] += r.tone
        d["n"] += 1
        d["mentions"] += r.mentions
        if d["lat"] is None and r.lat is not None and r.lon is not None:
            d["lat"], d["lon"] = r.lat, r.lon
    groups = {}
    for key, um in url_mentions.items():
        aggs[key]["n_urls"] = len(um)
        top = sorted(um.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_URLS_PER_GROUP]
        groups[key] = top
    for d in docs.values():
        d["tone"] = d.pop("tone_sum") / d["n"]
    return aggs, groups, docs


def group_domains(rows: list[Row]) -> dict:
    """Distinct source domains per (iso3, quad) group in this slot."""
    from ..detect.text import domain_of

    out: dict = defaultdict(set)
    for r in rows:
        d = domain_of(r.url)
        if d:
            out[(r.iso3, r.quad)].add(d)
    return out


def read_zip(content: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        infos = z.infolist()
        if not infos:
            raise ValueError("empty zip")
        if infos[0].file_size > MAX_UNZIPPED_BYTES:
            raise ValueError(f"zip member too large ({infos[0].file_size} bytes)")
        with z.open(infos[0]) as fh:
            data = fh.read(MAX_UNZIPPED_BYTES + 1)  # guards against a lying size header
        if len(data) > MAX_UNZIPPED_BYTES:
            raise ValueError("zip member too large")
        return data.decode("utf-8", errors="replace")


def slot_url(slot: str) -> str:
    return f"{BASE}/{slot}.export.CSV.zip"


def fetch_slot(http, slot: str):
    """Download and parse one slot. Returns (status, (rows, stats)) ; status 404 -> not published yet."""
    def handler(resp):
        rows, stats = parse_export(read_zip(resp.content))
        return (rows, stats), len(rows)

    return http.fetch("gdelt", slot_url(slot), handler=handler)


def fetch_pointer(http) -> str | None:
    def handler(resp):
        slot = pointer_slot(resp.text)
        return slot, 1 if slot else 0

    status, slot = http.fetch("gdelt-pointer", POINTER_URL, handler=handler)
    return slot if status == 200 else None
