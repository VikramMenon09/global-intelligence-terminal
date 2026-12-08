"""Text helpers: tokenising, URL canonicalisation, slug-to-title, date parsing.

Pure functions, no I/O.
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

STOPWORDS = frozenset(
    """a about above after again against all also am an and any are aren as at be because been before
    being below between both but by can cannot could did do does doing down during each few for from
    further had has have having he her here hers herself him himself his how i if in into is it its
    itself just me more most my myself no nor not now of off on once only or other our ours ourselves
    out over own same she should so some such than that the their theirs them themselves then there
    these they this those through to too under until up very was we were what when where which while
    who whom why will with would you your yours yourself yourselves
    says say said new news amp com www http https html htm php aspx via per
    today update updates latest live video watch""".split()
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

TRACKING_PARAMS = {"at_medium", "at_campaign", "fbclid", "gclid", "ref"}


def strip_html(text: str | None) -> str:
    """Remove tags, unescape entities, collapse whitespace."""
    if not text:
        return ""
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return _WS_RE.sub(" ", text).strip()


def tokenize(text: str | None, min_len: int = 3) -> list[str]:
    """Lower-case alphanumeric tokens of `min_len` or more, stopwords removed, order kept."""
    if not text:
        return []
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return [t for t in _TOKEN_RE.findall(text) if len(t) >= min_len and t not in STOPWORDS]


def canonical_url(url: str) -> str:
    """Lower-case scheme and host, drop `www.`, fragment, trailing slashes and tracking params."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if parts.port and not ((scheme == "http" and parts.port == 80) or (scheme == "https" and parts.port == 443)):
        host = f"{host}:{parts.port}"
    path = parts.path.rstrip("/")
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    ]
    return urlunsplit((scheme, host, path, urlencode(query), ""))


def is_valid_url(url: str | None) -> bool:
    """True for a well-formed http(s) URL that `canonical_url` and `domain_of` can handle.

    Rejects things like `http://[abc/x` and `http://a.com:99999/x`, which make
    urllib raise ValueError, plus control characters and non-http schemes.
    """
    if not url or not isinstance(url, str) or len(url) > 2048:
        return False
    if any(ord(c) < 33 or ord(c) == 127 for c in url):
        return False
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("http", "https"):
            return False
        host = parts.hostname
        parts.port  # noqa: B018  (raises ValueError for a bad port)
        if not host:
            return False
        canonical_url(url)
        return True
    except ValueError:
        return False


def domain_of(url: str) -> str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


_EXT_RE = re.compile(r"\.(?:html?|php\d?|aspx?|shtml|cms|jsp|amp|cfm)$", re.I)
_TRAILING_ID_RE = re.compile(
    r"[-_](?:\d{5,}|[0-9a-f]{8,}|(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{6,}|[a-z]{0,3}\d{6,}[a-z0-9]*)$", re.I)
_LEADING_DATE_RE = re.compile(r"^(?:\d{4}[-_]\d{2}[-_]\d{2}|\d{6,})[-_]")
_SECTION_WORDS = {
    "news", "world", "politics", "business", "sport", "sports", "article", "story", "stories",
    "index", "home", "main", "default", "amp", "live", "video", "videos", "opinion", "local",
    "national", "international", "us", "uk", "page", "post", "posts", "entry", "content",
}


def slug_to_title(url: str) -> tuple[str, bool]:
    """Derive a title from a URL slug. Returns (title, derived=True).

    Takes the last meaningful path segment, strips extensions and trailing ids,
    turns hyphens/underscores into spaces and applies sentence case.
    Falls back to the domain when no segment is usable.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return url[:80], True
    segs = [unquote(s) for s in parts.path.split("/") if s]
    for seg in reversed(segs):
        seg = _EXT_RE.sub("", seg)
        seg = _LEADING_DATE_RE.sub("", seg)
        seg = _TRAILING_ID_RE.sub("", seg)
        words = [w for w in re.split(r"[-_+\s]+", seg) if w]
        words = [w for w in words if not (w.isdigit() and len(w) >= 5)]
        alpha = [w for w in words if re.search(r"[^\W\d_]", w)]
        if len(alpha) < 2:
            continue
        if all(w.lower() in _SECTION_WORDS for w in alpha):
            continue
        title = " ".join(words)
        if len(re.findall(r"[^\W\d_]", title)) < 8:
            continue
        return title[0].upper() + title[1:], True
    return domain_of(url) or url[:80], True


# Extra noise tokens for judging derived (URL-slug) titles; not used by `tokenize`.
DERIVED_STOPWORDS = frozenset(
    "org net com gov edu co cn uk www html htm php index news article articles story".split())


def meaningful_title(title: str | None, domain: str | None = None, min_tokens: int = 3) -> bool:
    """False when a title is just the domain or has fewer than `min_tokens` meaningful tokens."""
    t = (title or "").strip().lower()
    if not t or (domain and t in (domain.lower(), "www." + domain.lower())):
        return False
    toks = [x for x in tokenize(t) if x not in DERIVED_STOPWORDS]
    return len(toks) >= min_tokens


def parse_datetime(value: str | None) -> datetime | None:
    """Parse RFC 822 style dates (and ISO 8601) to an aware UTC datetime.

    Handles `Fri, 4 Dec 2026 21:30:00 GMT`, `Fri, 04 Dec 2026 14:00:00 +0100`,
    `Mon, 07 Dec 2026 08:30:00 Z` and ISO strings. Returns None when unparseable.
    """
    if not value:
        return None
    s = value.strip()
    if not s:
        return None
    s2 = re.sub(r"\s+(Z|UT|UTC)$", " +0000", s)
    try:
        dt = parsedate_to_datetime(s2)
        if dt is not None:
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def iso_z(dt: datetime) -> str:
    """Aware datetime -> `YYYY-MM-DDTHH:MM:SSZ` in UTC."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_z(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def sentence_case(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:] if text else text
