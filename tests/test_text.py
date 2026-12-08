"""Known-answer tests for app/detect/text.py (ARCHITECTURE.md section 4, deduplication paragraph)."""
from __future__ import annotations

import pytest

from app.detect.text import (canonical_url, domain_of, is_valid_url, iso_z, parse_datetime, slug_to_title, strip_html,
                             tokenize)
from app.sources.rss import normalise_link


@pytest.mark.parametrize("raw, expected", [
    # scheme and host lower-cased, www. dropped, fragment dropped, utm_* dropped, path case kept
    ("HTTPS://WWW.Example.COM/Path/Story/?utm_source=x&utm_medium=y&id=5#frag",
     "https://example.com/Path/Story?id=5"),
    # trailing slashes
    ("https://example.com/a/b/", "https://example.com/a/b"),
    ("https://example.com/a/b///", "https://example.com/a/b"),
    ("https://example.com/", "https://example.com"),
    # at_medium / at_campaign (BBC)
    ("https://www.bbc.com/news/x-123?at_medium=RSS&at_campaign=rss&keep=1", "https://bbc.com/news/x-123?keep=1"),
    # fbclid, gclid, ref
    ("https://example.com/a?fbclid=IwAR1&gclid=abc&ref=twitter", "https://example.com/a"),
    # parameter names are matched case-insensitively
    ("https://example.com/a?UTM_Source=x&Ref=y&q=1", "https://example.com/a?q=1"),
    # fragment only
    ("https://example.com/a#section-2", "https://example.com/a"),
    # default port dropped, other ports kept
    ("https://example.com:443/a", "https://example.com/a"),
    ("http://example.com:80/a", "http://example.com/a"),
    ("https://example.com:8443/a", "https://example.com:8443/a"),
    # surviving query keeps its order
    ("https://example.com/a?b=2&a=1", "https://example.com/a?b=2&a=1"),
    # look-alike names are NOT tracking parameters
    ("https://example.com/a?reference=1&utmx=2", "https://example.com/a?reference=1&utmx=2"),
    # surrounding whitespace
    ("  https://www.example.com/a/  ", "https://example.com/a"),
    # http stays http (only the host/path are normalised)
    ("http://www.example.com/a", "http://example.com/a"),
])
def test_canonical_url_known_answers(raw, expected):
    assert canonical_url(raw) == expected


def test_canonical_url_makes_tracking_variants_equal():
    variants = [
        "https://www.example.com/story/",
        "HTTPS://EXAMPLE.COM/story?utm_campaign=a#top",
        "https://example.com/story?fbclid=zzz&gclid=yyy&ref=home",
    ]
    assert len({canonical_url(v) for v in variants}) == 1


def test_ecb_double_slash_link_is_normalised_then_canonicalised():
    # The ECB feed emits `.eu//press/...`. The feed layer collapses it; the result must canonicalise
    # to the same key as the single-slash form so the document is stored once.
    raw = "https://www.ecb.europa.eu//press/key/date/2026/html/ecb.sp261204~b7cc128979.en.html"
    single = "https://www.ecb.europa.eu/press/key/date/2026/html/ecb.sp261204~b7cc128979.en.html"
    assert normalise_link(raw) == single
    assert canonical_url(normalise_link(raw)) == canonical_url(single)
    assert canonical_url(single) == "https://ecb.europa.eu/press/key/date/2026/html/ecb.sp261204~b7cc128979.en.html"


def test_normalise_link_keeps_scheme_host_query_and_collapses_only_path_slashes():
    assert normalise_link("https://www.ecb.europa.eu//a///b?x=1") == "https://www.ecb.europa.eu/a/b?x=1"
    assert normalise_link("https://example.com") == "https://example.com"


def test_domain_of_strips_www_and_lowercases():
    assert domain_of("https://WWW.Sub.Example.com/x?y=1") == "sub.example.com"
    assert domain_of("not a url") == ""


@pytest.mark.parametrize("url, title", [
    # trailing numeric id stripped, hyphens to spaces, sentence case
    ("https://www.bbc.com/news/world-middle-east-12345678", "World middle east"),
    # extension stripped, original capitals after the first letter kept
    ("https://example.com/2026/12/07/Heavy-rains-flood-northern-Nigeria.html", "Heavy rains flood northern Nigeria"),
    # trailing hex id
    ("https://example.org/world/heavy-rains-flood-northern-nigeria-a1b2c3d4", "Heavy rains flood northern nigeria"),
    # leading ISO date stripped
    ("https://example.net/2026-12-07-heavy-rains-flood-nigeria", "Heavy rains flood nigeria"),
    # underscores behave like hyphens
    ("https://example.net/news/heavy_rains_flood_nigeria", "Heavy rains flood nigeria"),
])
def test_slug_to_title_known_answers(url, title):
    assert slug_to_title(url) == (title, True)


@pytest.mark.parametrize("url", [
    "https://www.example.com/news/",           # only a section word
    "https://www.example.com/",                # no path at all
    "https://www.example.com/12345678",        # only digits
])
def test_slug_to_title_falls_back_to_domain_and_is_flagged_derived(url):
    assert slug_to_title(url) == ("example.com", True)


def test_tokenize_lowercases_folds_accents_drops_stopwords_and_short_tokens():
    # tokens: the u s federal reserve says rates 25bp cut cafe
    # "the" stopword; "u","s" shorter than 3; "says" stopword -> kept: federal reserve rates 25bp cut cafe
    assert tokenize("The U.S. Federal-Reserve says rates, 25bp cut! Café") == [
        "federal", "reserve", "rates", "25bp", "cut", "cafe"]


def test_tokenize_min_len_and_empty_inputs():
    assert tokenize("ab abc abcd", min_len=4) == ["abcd"]
    assert tokenize("") == []
    assert tokenize(None) == []
    assert tokenize("the and of to") == []


def test_tokenize_drops_site_boilerplate_words():
    # "new", "news", "today", "live", "video", "watch" are listed stopwords
    assert tokenize("New video: watch live news today") == []


def test_strip_html_removes_tags_unescapes_and_collapses_whitespace():
    assert strip_html("<p>Rain &amp; floods</p><br/>  hit\n\nNigeria") == "Rain & floods hit Nigeria"
    assert strip_html(None) == ""


@pytest.mark.parametrize("raw, expected", [
    ("Fri, 4 Dec 2026 21:30:00 GMT", "2026-12-04T21:30:00Z"),
    ("Fri, 04 Dec 2026 14:00:00 +0100", "2026-12-04T13:00:00Z"),        # 14:00 at +01:00 is 13:00 UTC
    ("Mon, 07 Dec 2026 08:30:00 Z", "2026-12-07T08:30:00Z"),
    ("Mon, 07 Dec 2026 07:00:00 -0500", "2026-12-07T12:00:00Z"),        # 07:00 at -05:00 is 12:00 UTC
    ("2026-12-04T20:27:07Z", "2026-12-04T20:27:07Z"),
    ("2026-12-04T22:27:07+02:00", "2026-12-04T20:27:07Z"),
])
def test_parse_datetime_normalises_to_utc(raw, expected):
    assert iso_z(parse_datetime(raw)) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "not a date", "32 Foo 2026"])
def test_parse_datetime_returns_none_when_unparseable(raw):
    assert parse_datetime(raw) is None


@pytest.mark.parametrize("url, ok", [
    ("https://example.com/a", True),
    ("http://example.com/a?x=1#f", True),
    ("HTTPS://EXAMPLE.COM", True),
    ("https://example.com:8443/a", True),
    ("ftp://example.com/a", False),
    ("javascript:alert(1)", False),
    ("data:text/html,<script>alert(1)</script>", False),
    ("file:///etc/passwd", False),
    ("//example.com/a", False),
    ("/relative/path", False),
    ("http://[abc/x", False),                    # urllib raises ValueError on this
    ("http://a.com:99999/x", False),             # port out of range
    ("https:///path-without-host", False),
    ("https://example.com/a b", False),          # space is a control/space character
    ("https://example.com/a\nb", False),
    ("https://example.com/a\x7fb", False),
    ("", False),
    (None, False),
])
def test_is_valid_url_known_answers(url, ok):
    assert is_valid_url(url) is ok


def test_is_valid_url_rejects_overlong_urls():
    assert is_valid_url("https://example.com/" + "a" * 2000) is True        # 2021 characters
    assert is_valid_url("https://example.com/" + "a" * 2100) is False       # over 2048
