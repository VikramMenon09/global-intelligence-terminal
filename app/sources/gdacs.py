"""GDACS RSS (namespaced). Documents for all items; alerts for Orange and Red."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from defusedxml import ElementTree as ET

from ..detect.countries import ISO3_INFO, find_countries
from ..detect.text import is_valid_url, parse_datetime, strip_html
from . import RawDoc
from .rss import child_text, local

URL = "https://www.gdacs.org/xml/rss.xml"
ALERT_LEVELS = {"orange": "Orange", "red": "Red"}


def _float(s: str) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse(xml_bytes: bytes, stats: dict | None = None) -> list[RawDoc]:
    root = ET.fromstring(xml_bytes)
    docs: list[RawDoc] = []
    for item in root.iter():
        if local(item.tag) != "item":
            continue
        link = child_text(item, "link")
        # The feed publishes http:// report links; gdacs.org serves the same pages over https.
        if link and link.startswith("http://www.gdacs.org/"):
            link = "https://" + link[len("http://"):]
        title = re.sub(r"(,\s*)+,", ",", strip_html(child_text(item, "title")))  # blank names in country lists
        if not link or not title:
            continue
        if not is_valid_url(link):
            if stats is not None:
                stats["skipped_bad_url"] = stats.get("skipped_bad_url", 0) + 1
            continue
        lat = lon = None
        for ch in item:
            if local(ch.tag) == "Point":
                lat, lon = _float(child_text(ch, "lat")), _float(child_text(ch, "long"))
        iso_field = child_text(item, "iso3")
        countries = [c for c in re.split(r"[,;\s]+", iso_field.upper()) if c in ISO3_INFO]
        for iso in find_countries(child_text(item, "country")):
            if iso not in countries:
                countries.append(iso)
        level = child_text(item, "alertlevel")
        event_type = child_text(item, "eventtype")
        event_id = child_text(item, "eventid") or child_text(item, "guid")
        published = (parse_datetime(child_text(item, "pubDate"))
                     or parse_datetime(child_text(item, "dateadded")) or datetime.now(timezone.utc))
        doc = RawDoc(
            source_key="gdacs",
            url=link,
            title=title,
            summary=strip_html(child_text(item, "description"))[:1000],
            published_at=published,
            countries=countries,
            lat=lat,
            lon=lon,
        )
        if level.lower() in ALERT_LEVELS:
            facts = [f"GDACS alert level {ALERT_LEVELS[level.lower()]}"]
            sev = child_text(item, "severity")
            if sev:
                facts.append(f"Severity: {sev.strip()}")
            modified = parse_datetime(child_text(item, "datemodified")) or published
            doc.alert = {"ext_id": f"{event_type}{event_id}", "topic": "disaster", "facts": facts,
                         "first_seen": published, "last_seen": max(published, modified)}
        docs.append(doc)
    return docs


def fetch(http) -> list[RawDoc]:
    from .rss import note_skips, raise_status

    def handler(resp):
        stats: dict = {}
        docs = parse(resp.content, stats=stats)
        note_skips("gdacs", stats)
        return docs, len(docs)

    status, docs = http.fetch("gdacs", URL, handler=handler)
    if status != 200:
        raise_status("gdacs", status)
    return docs or []
