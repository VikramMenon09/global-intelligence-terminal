"""USGS earthquake GeoJSON (M4.5+, past day). Documents for all; alerts for M >= 6.0."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ..detect.countries import find_countries
from ..detect.text import is_valid_url
from . import RawDoc

URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"
ALERT_MAG = 6.0

# US state / territory words that appear at the end of USGS `place` strings.
_US_TAILS = {
    "Alaska", "Hawaii", "California", "Nevada", "Oregon", "Washington", "Oklahoma", "Texas", "Utah", "Idaho",
    "Montana", "Wyoming", "Puerto Rico", "Guam", "CA", "AK", "HI", "NV", "OR", "WA", "OK", "TX", "UT", "ID", "MT", "WY",
}


def parse(payload: dict, stats: dict | None = None) -> list[RawDoc]:
    docs: list[RawDoc] = []
    for f in payload.get("features", []):
        p = f.get("properties") or {}
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") or []
        mag, place, ms, url = p.get("mag"), p.get("place") or "unknown location", p.get("time"), p.get("url")
        if mag is None or not ms or not url:
            continue
        if not is_valid_url(url):
            if stats is not None:
                stats["skipped_bad_url"] = stats.get("skipped_bad_url", 0) + 1
            continue
        lon = coords[0] if len(coords) > 0 else None
        lat = coords[1] if len(coords) > 1 else None
        depth = coords[2] if len(coords) > 2 else None
        tail = place.rsplit(",", 1)[-1].strip()
        countries = find_countries(tail) or find_countries(place)
        if not countries and tail in _US_TAILS:
            countries = ["USA"]
        summary = f"Magnitude {mag} earthquake, {place}."
        if depth is not None:
            summary += f" Depth {depth:g} km."
        if p.get("tsunami"):
            summary += " Tsunami flag set by USGS."
        doc = RawDoc(
            source_key="usgs",
            url=url,
            title=p.get("title") or f"M {mag} - {place}",
            summary=summary,
            published_at=datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc),
            countries=countries,
            lat=lat,
            lon=lon,
        )
        if mag >= ALERT_MAG:
            facts = [f"USGS magnitude {mag}"]
            if depth is not None:
                facts.append(f"Depth {depth:g} km")
            doc.alert = {"ext_id": str(f.get("id") or url), "topic": "disaster", "facts": facts}
        docs.append(doc)
    return docs


def fetch(http) -> list[RawDoc]:
    from .rss import note_skips, raise_status

    def handler(resp):
        stats: dict = {}
        docs = parse(json.loads(resp.content), stats)
        note_skips("usgs", stats)
        return docs, len(docs)

    status, docs = http.fetch("usgs", URL, handler=handler)
    if status != 200:
        raise_status("usgs", status)
    return docs or []
