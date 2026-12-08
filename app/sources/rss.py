"""Generic RSS 2.0 parsing (defusedxml) and the press/news feeds built on it."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from defusedxml import ElementTree as ET

from ..detect.countries import find_countries
from ..detect.text import is_valid_url, parse_datetime, strip_html
from . import RawDoc

FEEDS = [
    {"key": "fed", "url": "https://www.federalreserve.gov/feeds/press_all.xml",
     "countries": ["USA"], "topic": "central-bank", "match_countries": False},
    {"key": "ecb_press", "url": "https://www.ecb.europa.eu/rss/press.html",
     "countries": [], "topic": "central-bank", "match_countries": False},
    {"key": "boe", "url": "https://www.bankofengland.co.uk/rss/news",
     "countries": ["GBR"], "topic": "central-bank", "match_countries": False},
    {"key": "un_news", "url": "https://news.un.org/feed/subscribe/en/news/all/rss.xml",
     "countries": [], "topic": "general", "match_countries": True},
]
FEED_BY_KEY = {f["key"]: f for f in FEEDS}


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def child_text(el, name: str) -> str:
    """Text of the first direct child whose local name is `name` ('' when missing)."""
    for ch in el:
        if local(ch.tag) == name:
            return (ch.text or "").strip()
    return ""


def normalise_link(link: str) -> str:
    """Collapse duplicate slashes in the path (ECB links contain `.eu//press`)."""
    m = re.match(r"^(https?://[^/]+)(/.*)?$", link.strip())
    if not m:
        return link.strip()
    return m.group(1) + re.sub(r"/{2,}", "/", m.group(2) or "")


def parse_items(xml_bytes: bytes, stats: dict | None = None) -> list[dict]:
    """RSS 2.0 items -> list of {title, link, description, pubdate (datetime|None), guid}."""
    root = ET.fromstring(xml_bytes)
    items = []
    for item in root.iter():
        if local(item.tag) != "item":
            continue
        link = child_text(item, "link") or child_text(item, "guid")
        title = strip_html(child_text(item, "title"))
        if not link or not title:
            continue
        link = normalise_link(link)
        if not is_valid_url(link):
            if stats is not None:
                stats["skipped_bad_url"] = stats.get("skipped_bad_url", 0) + 1
            continue
        items.append({
            "title": title,
            "link": link,
            "description": strip_html(child_text(item, "description")),
            "pubdate": parse_datetime(child_text(item, "pubDate")),
            "guid": child_text(item, "guid"),
        })
    return items


def to_docs(feed: dict, items: list[dict], now: datetime | None = None) -> list[RawDoc]:
    now = now or datetime.now(timezone.utc)
    docs = []
    for it in items:
        countries = list(feed["countries"])
        if feed["match_countries"]:
            countries = find_countries(it["title"] + " . " + it["description"])
        docs.append(RawDoc(
            source_key=feed["key"],
            url=it["link"],
            title=it["title"],
            summary=it["description"][:1000],
            published_at=it["pubdate"] or now,
            countries=countries,
        ))
    return docs


def fetch_feed(http, key: str) -> list[RawDoc]:
    feed = FEED_BY_KEY[key]

    def handler(resp):
        stats: dict = {}
        docs = to_docs(feed, parse_items(resp.content, stats))
        note_skips(key, stats)
        return docs, len(docs)

    status, docs = http.fetch(key, feed["url"], handler=handler)
    if status != 200:
        raise_status(key, status)
    return docs or []


def note_skips(key: str, stats: dict) -> None:
    if stats.get("skipped_bad_url"):
        logging.getLogger("gi.sources").warning("%s: skipped %d item(s) with malformed URLs", key, stats["skipped_bad_url"])


def raise_status(key: str, status: int):
    from ..http import FetchError
    raise FetchError(f"{key}: HTTP {status}")
