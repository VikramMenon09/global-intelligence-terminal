"""WHO Disease Outbreak News (OData JSON). Alerts for items published in the last 14 days."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from ..detect.countries import find_countries
from ..detect.text import is_valid_url, parse_datetime, strip_html
from . import RawDoc

URL = "https://www.who.int/api/news/diseaseoutbreaknews"
PARAMS = {"$top": "20", "$orderby": "PublicationDate desc"}
ITEM_URL = "https://www.who.int/emergencies/disease-outbreak-news/item/{}"
ALERT_DAYS = 14


def parse(payload: dict, now: datetime | None = None, stats: dict | None = None) -> list[RawDoc]:
    now = now or datetime.now(timezone.utc)
    docs: list[RawDoc] = []
    for it in payload.get("value", []):
        title = strip_html(it.get("OverrideTitle") or it.get("Title") or "")
        url_name = (it.get("UrlName") or "").strip().strip("/")
        if not url_name:
            url_name = (it.get("ItemDefaultUrl") or "").strip().strip("/")
        published = parse_datetime(it.get("PublicationDate"))
        if not title or not url_name or not published:
            continue
        if not is_valid_url(ITEM_URL.format(url_name)):
            if stats is not None:
                stats["skipped_bad_url"] = stats.get("skipped_bad_url", 0) + 1
            continue
        summary = strip_html(it.get("Summary") or it.get("Overview") or "")[:600]
        doc = RawDoc(
            source_key="who",
            url=ITEM_URL.format(url_name),
            title=title,
            summary=summary,
            published_at=published,
            countries=find_countries(title),
        )
        if now - published <= timedelta(days=ALERT_DAYS):
            doc.alert = {"ext_id": it.get("DonId") or url_name, "topic": "health",
                         "facts": [f"WHO disease outbreak notice {it.get('DonId') or url_name}"]}
        docs.append(doc)
    return docs


def fetch(http) -> list[RawDoc]:
    from .rss import note_skips, raise_status

    def handler(resp):
        stats: dict = {}
        docs = parse(json.loads(resp.content), stats=stats)
        note_skips("who", stats)
        return docs, len(docs)

    status, docs = http.fetch("who", URL, params=PARAMS, headers={"Accept": "application/json"}, handler=handler)
    if status != 200:
        raise_status("who", status)
    return docs or []
