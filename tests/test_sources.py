"""Source parsers fed with recorded payloads through a mocked HTTP layer (no network)."""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timezone
from calendar import timegm

import httpx
import pytest

from app import db
from app.detect.text import iso_z
from app.http import FetchError
from app.sources import ecb, gdacs, rss, treasury, usgs, who, worldbank
from tests.helpers import Router, count_items_newer_than, fixture_bytes, standard_router

ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def fetch_ok(make_http, key):
    return rss.fetch_feed(make_http(standard_router()), key)


# ------------------------------------------------------------------ RSS press feeds

@pytest.mark.parametrize("key, fixture, expected_items", [
    ("fed", "fed_rss.xml", 20), ("ecb_press", "ecb_rss.xml", 15), ("boe", "boe_rss.xml", 50), ("un_news", "un_news_rss.xml", 30),
])
def test_feed_item_count_matches_the_number_of_items_in_the_recorded_xml(make_http, key, fixture, expected_items):
    raw = fixture_bytes(fixture)
    assert len(re.findall(rb"<item[ >]", raw)) == expected_items      # counted straight from the file
    docs = fetch_ok(make_http, key)
    assert len(docs) == expected_items


@pytest.mark.parametrize("key", ["fed", "ecb_press", "boe", "un_news"])
def test_feed_documents_have_required_fields_utc_dates_and_https_links(make_http, key):
    docs = fetch_ok(make_http, key)
    assert docs
    for d in docs:
        assert d.source_key == key
        assert d.title.strip() and d.title == d.title.strip()
        assert d.url.startswith("https://"), d.url
        assert d.published_at.tzinfo is not None and d.published_at.utcoffset().total_seconds() == 0
        assert ISO_Z.match(iso_z(d.published_at))
        assert len(d.summary) <= 1000
    assert len({d.url for d in docs}) == len(docs)


def test_fed_first_item_known_answer(make_http):
    d = fetch_ok(make_http, "fed")[0]
    assert d.title == "Federal Reserve Board announces approval of application by First Bancorp"
    assert d.url == "https://www.federalreserve.gov/newsevents/pressreleases/orders20261204a.htm"
    assert iso_z(d.published_at) == "2026-12-04T21:30:00Z"          # "Fri, 4 Dec 2026 21:30:00 GMT"
    assert d.countries == ["USA"]


def test_ecb_links_have_no_double_slash_and_dates_convert_from_cet(make_http):
    docs = fetch_ok(make_http, "ecb_press")
    for d in docs:
        assert "//" not in d.url.split("://", 1)[1], d.url
    first = docs[0]
    assert first.url == "https://www.ecb.europa.eu/press/key/date/2026/html/ecb.sp261204_1~02a5cfc894.en.pdf"
    assert first.title.startswith("Philip R. Lane: The next decade")      # leading space in the XML is trimmed
    assert iso_z(first.published_at) == "2026-12-04T13:00:00Z"            # 14:00 +0100
    assert first.countries == []


def test_boe_dates_with_a_trailing_Z_zone_parse_as_utc(make_http):
    d = fetch_ok(make_http, "boe")[0]
    assert iso_z(d.published_at) == "2026-12-07T08:30:00Z"                # "Mon, 07 Dec 2026 08:30:00 Z"
    assert d.countries == ["GBR"]
    assert d.url.startswith("https://www.bankofengland.co.uk/news/2026/december/fca-and-bank-of-england")


def test_un_news_dates_convert_from_est_and_countries_come_from_the_text(make_http):
    d = fetch_ok(make_http, "un_news")[0]
    assert d.title.startswith("World News in Brief: Heavy rains in Gaza, hunger worsens in Yemen")
    assert {"YEM", "SDN"} <= set(d.countries)           # Yemen and Sudan are named in the headline
    assert iso_z(d.published_at) == "2026-12-07T12:00:00Z"               # 07:00 -0500


def test_items_without_a_link_or_title_are_skipped():
    xml = b"""<rss version="2.0"><channel>
      <item><title>Has all fields</title><link>https://example.com/a</link><pubDate>Mon, 07 Dec 2026 08:30:00 GMT</pubDate></item>
      <item><title>No link</title></item>
      <item><link>https://example.com/b</link></item>
      <item><title>Bad scheme</title><link>javascript:alert(1)</link></item>
      <item><title>Relative</title><link>/relative/path</link></item>
    </channel></rss>"""
    items = rss.parse_items(xml)
    assert [i["link"] for i in items] == ["https://example.com/a"]


def test_missing_pubdate_falls_back_to_now():
    now = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
    docs = rss.to_docs(rss.FEED_BY_KEY["fed"], [{"title": "t", "link": "https://x.org/a", "description": "", "pubdate": None, "guid": ""}], now)
    assert docs[0].published_at == now


def test_xml_with_an_external_entity_is_rejected_not_expanded(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-CONTENT")
    xml = f"""<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file://{secret}">]>
      <rss><channel><item><title>&x;</title><link>https://example.com/a</link></item></channel></rss>""".encode()
    with pytest.raises(Exception) as exc:
        rss.parse_items(xml)
    assert "TOP-SECRET-CONTENT" not in str(exc.value)


# ------------------------------------------------------------------------- USGS

def test_usgs_item_count_fields_and_dates(make_http):
    payload = json.loads(fixture_bytes("usgs_quakes.json"))
    docs = usgs.fetch(make_http(standard_router()))
    assert len(docs) == len(payload["features"]) == payload["metadata"]["count"] == 13
    for f, d in zip(payload["features"], docs):
        assert d.source_key == "usgs"
        assert d.url == f["properties"]["url"] and d.url.startswith("https://")
        assert d.title == f["properties"]["title"]
        # epoch milliseconds -> UTC, checked with calendar.timegm
        assert d.published_at == datetime.fromtimestamp(f["properties"]["time"] // 1000, tz=timezone.utc).replace(
            microsecond=(f["properties"]["time"] % 1000) * 1000)
        assert ISO_Z.match(iso_z(d.published_at))
        assert (d.lon, d.lat) == tuple(f["geometry"]["coordinates"][:2])


def test_usgs_known_country_tags(make_http):
    docs = usgs.fetch(make_http(standard_router()))
    by_title = {d.title: d for d in docs}
    assert by_title["M 4.9 - 174 km NNW of Sola, Vanuatu"].countries == ["VUT"]
    assert by_title["M 5.0 - 133 km ENE of Diego de Almagro, Chile"].countries == ["CHL"]
    assert by_title["M 4.5 - 15 km SSE of Nakashibetsu, Japan"].countries == ["JPN"]


def test_usgs_recorded_day_has_no_alert_because_the_largest_magnitude_is_below_six():
    payload = json.loads(fixture_bytes("usgs_quakes.json"))
    assert max(f["properties"]["mag"] for f in payload["features"]) < 6.0
    assert not any(d.alert for d in usgs.parse(payload))


def test_usgs_alert_threshold_is_magnitude_six_inclusive():
    payload = json.loads(fixture_bytes("usgs_quakes.json"))
    feats = []
    for mag in (5.9, 6.0, 7.2):
        f = copy.deepcopy(payload["features"][0])
        f["properties"].update(mag=mag, url=f"https://earthquake.usgs.gov/earthquakes/eventpage/m{mag}", title=f"M {mag} test")
        f["id"] = f"id{mag}"
        feats.append(f)
    docs = usgs.parse({"features": feats})
    assert [bool(d.alert) for d in docs] == [False, True, True]
    assert docs[1].alert["ext_id"] == "id6.0" and docs[1].alert["topic"] == "disaster"
    assert docs[1].alert["facts"][0] == "USGS magnitude 6.0"


def test_usgs_skips_features_missing_magnitude_time_or_url():
    payload = json.loads(fixture_bytes("usgs_quakes.json"))
    good = payload["features"][0]
    bad = [copy.deepcopy(good) for _ in range(3)]
    bad[0]["properties"]["mag"] = None
    bad[1]["properties"]["time"] = None
    bad[2]["properties"]["url"] = None
    assert len(usgs.parse({"features": bad + [good]})) == 1


# ------------------------------------------------------------------------ GDACS

def test_gdacs_items_alerts_and_countries(make_http):
    docs = gdacs.fetch(make_http(standard_router()))
    assert len(docs) == 4                                        # trimmed fixture: 3 green items + 1 orange
    assert [bool(d.alert) for d in docs] == [False, False, False, True]
    flood, quake, _, drought = docs
    assert flood.countries == ["IDN"] and quake.countries == ["PNG"]
    assert (flood.lat, flood.lon) == (-4.5702304, 103.9249537)
    assert iso_z(flood.published_at) == "2026-12-02T07:31:12Z"
    assert drought.alert["ext_id"] == "DR1023877"
    assert drought.alert["facts"][0] == "GDACS alert level Orange"
    assert "BRA" in drought.countries and "ABW" in drought.countries
    assert iso_z(drought.alert["last_seen"]) == "2026-12-07T05:57:11Z"      # gdacs:datemodified


@pytest.mark.parametrize("level, is_alert", [("Green", False), ("Orange", True), ("Red", True), ("orange", True)])
def test_gdacs_alert_levels(level, is_alert):
    xml = fixture_bytes("gdacs_trimmed.xml").decode("utf-8-sig")
    xml = xml.replace("<gdacs:alertlevel>Green</gdacs:alertlevel>", f"<gdacs:alertlevel>{level}</gdacs:alertlevel>", 1)
    assert bool(gdacs.parse(xml.encode())[0].alert) is is_alert


def test_gdacs_links_are_https(make_http):
    # The brief for this suite asks that every stored source link be https.
    for d in gdacs.fetch(make_http(standard_router())):
        assert d.url.startswith("https://"), d.url


def test_gdacs_links_are_http_or_https_at_minimum(make_http):
    for d in gdacs.fetch(make_http(standard_router())):
        assert d.url.lower().startswith(("http://", "https://"))


# -------------------------------------------------------------------------- WHO

def test_who_items_dates_urls_and_alert_window(make_http):
    payload = json.loads(fixture_bytes("who_don.json"))
    docs = who.fetch(make_http(standard_router()))
    assert len(docs) == len(payload["value"]) == 2
    first = docs[0]
    assert first.url == "https://www.who.int/emergencies/disease-outbreak-news/item/2026-DON632"
    assert first.title.startswith("Ebola disease caused by Bundibugyo virus")
    assert iso_z(first.published_at) == "2026-12-04T20:27:07Z"
    assert first.countries == ["COD"]
    for d in docs:
        assert d.url.startswith("https://") and ISO_Z.match(iso_z(d.published_at)) and d.summary


def test_who_alert_only_when_published_within_14_days():
    payload = json.loads(fixture_bytes("who_don.json"))
    within = datetime(2026, 12, 18, 20, 27, 7, tzinfo=timezone.utc)      # 14 d after DON632 (12-04T20:27:07Z)
    after = datetime(2026, 12, 18, 20, 27, 8, tzinfo=timezone.utc)       # 1 s later
    d1 = who.parse(payload, now=within)
    d2 = who.parse(payload, now=after)
    assert bool(d1[0].alert) is True and bool(d2[0].alert) is False
    assert d1[0].alert["ext_id"] == "2026-DON632" and d1[0].alert["topic"] == "health"


# -------------------------------------------------------------------- indicators

def test_world_bank_rows_known_answers_and_skips():
    payload = json.loads(fixture_bytes("worldbank.json"))
    rows, skipped = worldbank.parse(payload, "NY.GDP.MKTP.KD.ZG", "GDP growth (annual %)", "%")
    assert skipped == 0
    assert [(r["country"], r["period"]) for r in rows] == [("USA", "2025"), ("USA", "2024"), ("USA", "2023")]
    assert rows[0]["value"] == pytest.approx(2.16138195623856)
    assert rows[0]["source_key"] == "worldbank" and rows[0]["unit"] == "%"
    # aggregates and null values are dropped
    extra = copy.deepcopy(payload)
    extra[1].append({**extra[1][0], "countryiso3code": "ARB", "country": {"id": "1A", "value": "Arab World"}})
    extra[1].append({**extra[1][0], "countryiso3code": "FRA", "value": None})
    rows, skipped = worldbank.parse(extra, "X", "x", "%")
    assert len(rows) == 3 and skipped == 2


def test_world_bank_rejects_an_unexpected_payload_shape():
    with pytest.raises(ValueError):
        worldbank.parse({"message": [{"id": "120"}]}, "X", "x", "%")


def test_world_bank_fetch_requests_each_indicator_with_mrnev(make_http):
    router = standard_router()
    rows = worldbank.fetch(make_http(router))
    assert len(rows) == 9 and {r["code"] for r in rows} == {c for c, _, _ in worldbank.INDICATORS}
    wb = [r for r in router.requests if r.url.host == "api.worldbank.org"]
    assert len(wb) == 3 and all(r.url.params["mrnev"] == "1" and r.url.params["format"] == "json" for r in wb)


def test_ecb_reference_rate_rows(make_http):
    rows = ecb.fetch(make_http(standard_router()))
    assert [(r["period"], r["value"]) for r in rows] == [("2026-12-03", 1.0827), ("2026-12-04", 1.0801), ("2026-12-07", 1.0865)]
    assert all(r["country"] == "EMU" and r["unit"] == "USD per EUR" and r["source_key"] == "ecb_fx" for r in rows)


def test_ecb_rows_with_a_blank_value_are_skipped():
    text = "TIME_PERIOD,OBS_VALUE\n2026-12-03,1.08\n2026-12-04,\n,1.09\n"
    assert [r["period"] for r in ecb.parse(text)] == ["2026-12-03"]


def test_treasury_keeps_only_the_latest_record_date_and_known_securities(make_http):
    rows = treasury.fetch(make_http(standard_router()))
    assert sorted((r["code"], r["value"], r["period"]) for r in rows) == [
        ("TREASURY.AVG_RATE.BILLS", 4.101, "2026-11-30"), ("TREASURY.AVG_RATE.NOTES", 3.451, "2026-11-30")]
    assert all(r["country"] == "USA" for r in rows)
    payload = json.loads(fixture_bytes("treasury_fiscal.json"))
    older = copy.deepcopy(payload["data"][0])
    older["record_date"] = "2026-10-31"
    other = {**payload["data"][0], "security_desc": "Savings Bonds"}
    parsed = treasury.parse({"data": payload["data"] + [older, other]})
    assert {r["period"] for r in parsed} == {"2026-11-30"} and len(parsed) == 2
    assert treasury.parse({"data": []}) == []


# ------------------------------------------------- failures are contained and logged

def log_rows(source_key):
    return [dict(r) for r in db.conn().execute("SELECT * FROM fetch_log WHERE source_key=? ORDER BY id", (source_key,))]


def test_successful_fetch_is_logged_with_item_count(make_http):
    rss.fetch_feed(make_http(standard_router()), "fed")
    (row,) = log_rows("fed")
    assert (row["ok"], row["http_status"], row["items"], row["error"]) == (1, 200, 20, None)


def test_http_500_is_retried_then_logged_as_a_failure(make_http):
    router = Router().add(rss.FEED_BY_KEY["fed"]["url"], b"boom", status=500)
    with pytest.raises(FetchError):
        rss.fetch_feed(make_http(router), "fed")
    assert router.hits(rss.FEED_BY_KEY["fed"]["url"]) == 3          # first attempt + 2 retries
    (row,) = log_rows("fed")
    assert row["ok"] == 0 and row["http_status"] == 500 and row["error"] == "HTTP 500"


def test_http_404_is_not_retried_and_is_logged(make_http):
    router = Router()
    with pytest.raises(FetchError):
        rss.fetch_feed(make_http(router), "fed")
    assert len(router.requests) == 1
    assert log_rows("fed")[0]["http_status"] == 404


def test_transport_error_is_logged_and_raised_as_fetch_error(make_http):
    router = Router().add(usgs.URL, exc=httpx.ConnectError("connection refused"))
    with pytest.raises(FetchError):
        usgs.fetch(make_http(router))
    (row,) = log_rows("usgs")
    assert row["ok"] == 0 and "ConnectError" in row["error"]


def test_malformed_payload_is_logged_as_a_parse_error(make_http):
    router = Router().add(rss.FEED_BY_KEY["boe"]["url"], b"<rss><channel><item>")
    with pytest.raises(FetchError, match="parse error"):
        rss.fetch_feed(make_http(router), "boe")
    (row,) = log_rows("boe")
    assert row["ok"] == 0 and row["error"].startswith("parse error")


def test_a_failing_source_does_not_stop_the_others_in_a_full_cycle(make_http, fixed_now):
    from app.pipeline import Pipeline
    import threading
    router = standard_router()
    router.add(rss.FEED_BY_KEY["fed"]["url"], b"boom", status=503)
    router.add(usgs.URL, exc=httpx.ReadTimeout("slow"))
    router.add(who.URL, b"{not json")
    pipe = Pipeline(make_http(router), threading.Event())
    assert pipe.run_cycle("test") is True
    docs_by_source = {r["source_key"]: r["n"] for r in db.conn().execute(
        "SELECT source_key, COUNT(*) AS n FROM documents GROUP BY source_key")}
    # healthy sources stored their documents (detection prunes feed items older than 30 days, so the expected
    # count is the number of items published inside that window, counted from the raw XML) ...
    for key, fixture in (("boe", "boe_rss.xml"), ("ecb_press", "ecb_rss.xml"), ("un_news", "un_news_rss.xml")):
        assert docs_by_source[key] == count_items_newer_than(fixture, fixed_now, 30), key
    assert docs_by_source["boe"] > 0
    assert docs_by_source["gdacs"] == 4
    # ... the three broken ones stored nothing
    assert not {"fed", "usgs", "who"} & set(docs_by_source)
    # and each failure is in fetch_log
    assert log_rows("fed")[-1]["ok"] == 0 and log_rows("fed")[-1]["http_status"] == 503
    assert log_rows("usgs")[-1]["ok"] == 0 and "ReadTimeout" in log_rows("usgs")[-1]["error"]
    assert log_rows("who")[-1]["ok"] == 0 and "parse error" in log_rows("who")[-1]["error"]
    from app.pipeline import STATE
    assert STATE.snapshot()["last_ok"] is True            # the cycle itself did not fail
    # indicators still refreshed after the feed failures
    assert db.conn().execute("SELECT COUNT(*) AS n FROM indicators").fetchone()["n"] > 0


# ---------------------------------------------------------- malformed URLs are skipped, not fatal

def test_feed_items_with_malformed_urls_are_skipped_and_counted():
    xml = b"""<rss version="2.0"><channel>
      <item><title>Good</title><link>https://example.com/good</link></item>
      <item><title>Bad bracket</title><link>http://[abc/x</link></item>
      <item><title>Bad port</title><link>http://example.com:99999/x</link></item>
      <item><title>Space</title><link>https://example.com/a b</link></item>
      <item><title>Another good</title><link>https://example.org/good-2</link></item>
    </channel></rss>"""
    stats: dict = {}
    items = rss.parse_items(xml, stats)
    assert [i["link"] for i in items] == ["https://example.com/good", "https://example.org/good-2"]
    assert stats["skipped_bad_url"] == 3


def test_a_feed_with_one_bad_url_still_yields_the_rest_through_fetch(make_http):
    xml = (b'<rss version="2.0"><channel><item><title>Good</title><link>https://example.com/good</link></item>'
           b'<item><title>Bad</title><link>http://[abc/x</link></item></channel></rss>')
    router = Router().add(rss.FEED_BY_KEY["fed"]["url"], xml)
    docs = rss.fetch_feed(make_http(router), "fed")
    assert [d.url for d in docs] == ["https://example.com/good"]
    assert log_rows("fed")[0]["ok"] == 1 and log_rows("fed")[0]["items"] == 1


def test_usgs_features_with_malformed_urls_are_skipped():
    payload = json.loads(fixture_bytes("usgs_quakes.json"))
    bad = copy.deepcopy(payload["features"][0])
    bad["properties"]["url"] = "http://[broken/x"
    assert len(usgs.parse({"features": [bad, payload["features"][1]]})) == 1
