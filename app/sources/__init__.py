"""Source registry and the RawDoc structure shared by feed fetchers."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class RawDoc:
    """A document as fetched, before storage."""
    source_key: str
    url: str
    title: str
    published_at: datetime
    summary: str = ""
    countries: list[str] = field(default_factory=list)
    lat: float | None = None
    lon: float | None = None
    tone: float | None = None
    title_derived: bool = False
    # When set, the pipeline also raises an `alert` event for this document:
    # {"ext_id": str, "topic": str, "facts": [str, ...]}
    alert: dict | None = None


# key, name, kind, licence, needs_key, env-var(s) whose presence means a key is set,
# homepage, data label ("live" sources age into "cached"; others are fixed).
SOURCES: list[dict] = [
    {"key": "gdelt", "name": "GDELT Events 2.0", "kind": "events",
     "licence": "Free to use with citation (GDELT terms)", "needs_key": False,
     "homepage": "https://www.gdeltproject.org/", "label": "live"},
    {"key": "fed", "name": "Federal Reserve press releases", "kind": "feed",
     "licence": "US Government publication; see federalreserve.gov terms", "needs_key": False,
     "homepage": "https://www.federalreserve.gov/feeds/feeds.htm", "label": "live"},
    {"key": "ecb_press", "name": "ECB press and speeches", "kind": "feed",
     "licence": "ECB reuse policy (attribution); see ecb.europa.eu", "needs_key": False,
     "homepage": "https://www.ecb.europa.eu/", "label": "live"},
    {"key": "boe", "name": "Bank of England news", "kind": "feed",
     "licence": "See Bank of England terms of use", "needs_key": False,
     "homepage": "https://www.bankofengland.co.uk/", "label": "live"},
    {"key": "un_news", "name": "UN News", "kind": "feed",
     "licence": "See United Nations terms of use", "needs_key": False,
     "homepage": "https://news.un.org/", "label": "live"},
    {"key": "usgs", "name": "USGS earthquakes (M4.5+, past day)", "kind": "alerts",
     "licence": "US Government public domain", "needs_key": False,
     "homepage": "https://earthquake.usgs.gov/", "label": "live"},
    {"key": "gdacs", "name": "GDACS disaster alerts", "kind": "alerts",
     "licence": "Public domain (per feed copyright field)", "needs_key": False,
     "homepage": "https://www.gdacs.org/", "label": "live"},
    {"key": "who", "name": "WHO disease outbreak news", "kind": "alerts",
     "licence": "See WHO terms of use", "needs_key": False,
     "homepage": "https://www.who.int/emergencies/disease-outbreak-news", "label": "live"},
    {"key": "worldbank", "name": "World Bank indicators", "kind": "indicators",
     "licence": "CC BY 4.0", "needs_key": False,
     "homepage": "https://data.worldbank.org/", "label": "historical"},
    {"key": "ecb_fx", "name": "ECB euro reference rates", "kind": "indicators",
     "licence": "ECB reuse policy (attribution); see ecb.europa.eu", "needs_key": False,
     "homepage": "https://data.ecb.europa.eu/", "label": "delayed"},
    {"key": "treasury", "name": "US Treasury average interest rates", "kind": "indicators",
     "licence": "US Government open data (FiscalData)", "needs_key": False,
     "homepage": "https://fiscaldata.treasury.gov/", "label": "historical"},
    # Keyed sources: listed, never fetched.
    {"key": "fred", "name": "FRED (St. Louis Fed)", "kind": "indicators",
     "licence": "FRED terms of use; free API key required", "needs_key": True, "env": ["FRED_API_KEY"],
     "homepage": "https://fred.stlouisfed.org/", "label": None,
     "key_env": "FRED_API_KEY",
     "unlocks": "Adds US and international macroeconomic time series (rates, inflation, employment) from FRED to country pages."},
    {"key": "acled", "name": "ACLED conflict events", "kind": "events",
     "licence": "ACLED terms; free registration and token required", "needs_key": True,
     "env": ["ACLED_EMAIL", "ACLED_TOKEN"], "homepage": "https://acleddata.com/", "label": None,
     "key_env": "ACLED_EMAIL, ACLED_TOKEN",
     "unlocks": "Adds human-coded armed conflict and protest events, a more reliable conflict signal than GDELT's machine coding."},
    {"key": "reliefweb", "name": "ReliefWeb reports", "kind": "feed",
     "licence": "ReliefWeb terms; approved appname required", "needs_key": True, "env": ["RELIEFWEB_APPNAME"],
     "homepage": "https://reliefweb.int/", "label": None,
     "key_env": "RELIEFWEB_APPNAME",
     "unlocks": "Adds humanitarian situation reports and disaster updates from UN OCHA's ReliefWeb."},
]

SOURCE_BY_KEY = {s["key"]: s for s in SOURCES}
IMPLEMENTED = [s["key"] for s in SOURCES if not s["needs_key"]]
ENABLED_BY_DEFAULT = list(IMPLEMENTED)

# Topic used for documents of a source when an event is built from them.
SOURCE_TOPIC = {
    "fed": "central-bank", "ecb_press": "central-bank", "boe": "central-bank",
    "usgs": "disaster", "gdacs": "disaster", "who": "health", "un_news": "general",
    "gdelt": "general",
}
