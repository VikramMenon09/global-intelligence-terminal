"""HTTP API (ARCHITECTURE.md sections 6 and 9) via FastAPI's TestClient on a temporary database."""
from __future__ import annotations

import csv
import io
import json
import re

import pytest

from app import VERSION, db
from app.sources import SOURCES

ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
TOPICS = {"verbal-cooperation", "material-cooperation", "verbal-conflict", "material-conflict",
          "central-bank", "disaster", "health", "general"}
SUMMARY_KEYS = {"id", "kind", "title", "countries", "topic", "first_seen", "last_seen", "score", "volume_z", "tone_z",
                "observed", "baseline_median", "baseline_n", "n_docs", "n_domains", "data_label"}
DOC_KEYS = {"n", "id", "title", "title_derived", "url", "domain", "source_key", "source_name", "published_at",
            "fetched_at", "tone", "data_label"}


def assert_error(resp, status, code=None):
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}, body
    assert set(body["error"]) == {"code", "message"}, body
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    if code:
        assert body["error"]["code"] == code
    return body["error"]


def all_events(client, **params):
    r = client.get("/api/events", params={"limit": 200, **params})
    assert r.status_code == 200, r.text
    return r.json()["items"]


# ----------------------------------------------------------------------------- health

def test_health_shape_and_values(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    h = r.json()
    assert h["status"] == "ok" and h["version"] == VERSION == "0.1.0"
    assert h["schema_version"] == db.LATEST_VERSION
    assert set(h["counts"]) == {"documents", "events", "indicators"}
    for table, n in h["counts"].items():
        assert n == db.conn().execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"] > 0
    assert set(h["ingest"]) >= {"running", "phase", "progress", "message", "last_run", "next_run", "last_ok", "last_error"}
    assert h["ingest"]["running"] is False
    assert h["baseline_hours"] == 24                      # 25 complete hours seeded, the newest is the one being scored


def test_health_on_an_empty_database(empty_client):
    h = empty_client.get("/api/health").json()
    assert h["counts"] == {"documents": 0, "events": 0, "indicators": 0}
    assert h["baseline_hours"] == 0 and h["status"] == "ok"


def test_ingest_status_matches_the_health_ingest_block(client):
    assert client.get("/api/ingest/status").json() == client.get("/api/health").json()["ingest"]


# ----------------------------------------------------------------------------- events

def test_events_list_shape_matches_the_section_9_contract(client):
    body = client.get("/api/events").json()
    assert set(body) == {"total", "items"}
    assert body["total"] >= len(body["items"]) > 0
    for e in body["items"]:
        assert set(e) == SUMMARY_KEYS
        assert e["kind"] in {"anomaly", "cluster", "alert"} and e["topic"] in TOPICS
        assert ISO_Z.match(e["first_seen"]) and ISO_Z.match(e["last_seen"]) and e["first_seen"] <= e["last_seen"]
        assert 0.0 <= e["score"] <= 100.0
        assert all(set(c) == {"iso3", "name"} and len(c["iso3"]) == 3 for c in e["countries"])
        assert e["n_docs"] >= 1 and e["n_domains"] >= 1
        assert e["data_label"] in {"live", "cached", "estimated"}   # estimated: cluster whose documents all have URL-derived titles
        if e["kind"] == "anomaly":
            assert None not in (e["volume_z"], e["tone_z"], e["observed"], e["baseline_median"], e["baseline_n"])
        else:
            assert (e["volume_z"], e["tone_z"], e["observed"], e["baseline_median"], e["baseline_n"]) == (None,) * 5


def test_the_seeded_anomaly_is_reported_with_rounded_hand_computed_numbers(client):
    (a,) = all_events(client, kind="anomaly")
    assert a["title"] == "Material conflict coverage spike: Nigeria"
    assert a["countries"] == [{"iso3": "NGA", "name": "Nigeria"}]
    assert a["topic"] == "material-conflict"
    assert (a["observed"], a["baseline_median"], a["baseline_n"]) == (32, 5.0, 24)
    assert a["volume_z"] == 3.64 and a["tone_z"] == 0.0           # (32-5)/7.413 = 3.642 ; tone flat
    assert a["score"] == 82.1 and a["n_docs"] == 4 and a["n_domains"] == 4
    assert (a["first_seen"], a["last_seen"]) == ("2026-12-08T04:00:00Z", "2026-12-08T05:00:00Z")


def test_events_default_sort_is_by_score_descending(client):
    scores = [e["score"] for e in all_events(client)]
    assert scores == sorted(scores, reverse=True)
    assert scores == [e["score"] for e in all_events(client, sort="score")]


def test_sort_recent_orders_by_last_seen_descending(client):
    items = all_events(client, sort="recent")
    seen = [e["last_seen"] for e in items]
    assert seen == sorted(seen, reverse=True) and len(set(e["id"] for e in items)) == len(items)


def test_pagination_pages_partition_the_full_list(client):
    full = all_events(client)
    total = client.get("/api/events", params={"limit": 1}).json()["total"]
    assert total == len(full) >= 4
    paged = []
    for offset in range(total):
        body = client.get("/api/events", params={"limit": 1, "offset": offset}).json()
        assert body["total"] == total and len(body["items"]) == 1
        paged += body["items"]
    assert [e["id"] for e in paged] == [e["id"] for e in full]
    beyond = client.get("/api/events", params={"offset": total + 10}).json()
    assert beyond == {"total": total, "items": []}
    assert len(client.get("/api/events", params={"limit": 2, "offset": 1}).json()["items"]) == 2


@pytest.mark.parametrize("params", [
    {"limit": 500}, {"limit": 201}, {"limit": 0}, {"limit": -5}, {"limit": "abc"}, {"offset": -1}, {"offset": "x"},
    {"kind": "bogus"}, {"sort": "random"}, {"min_score": 101}, {"min_score": -1}, {"since_hours": 0}, {"since_hours": -3},
    {"since_hours": 100000}, {"q": "x" * 201},
])
def test_invalid_query_values_are_rejected_with_the_error_shape(client, params):
    assert_error(client.get("/api/events", params=params), 422, "validation_error")


def test_limit_200_is_accepted(client):
    assert client.get("/api/events", params={"limit": 200}).status_code == 200
    assert client.get("/api/events", params={"limit": 1}).status_code == 200


def test_filter_by_kind_counts_match_the_unfiltered_list(client):
    everything = all_events(client)
    for kind in ("anomaly", "cluster", "alert"):
        body = client.get("/api/events", params={"kind": kind, "limit": 200}).json()
        expected = [e for e in everything if e["kind"] == kind]
        assert body["total"] == len(expected) == len(body["items"])
        assert {e["id"] for e in body["items"]} == {e["id"] for e in expected}
    assert len(all_events(client, kind="alert")) == 3


def test_filter_by_country_is_case_insensitive_and_exact(client):
    nga = all_events(client, country="NGA")
    assert [e["kind"] for e in nga] == ["anomaly"]
    assert {e["id"] for e in all_events(client, country="nga")} == {e["id"] for e in nga}
    assert all_events(client, country="ZZZ") == []
    brazil = all_events(client, country="BRA")
    assert brazil and all(any(c["iso3"] == "BRA" for c in e["countries"]) for e in brazil)


def test_filter_by_topic(client):
    health = all_events(client, topic="health")
    assert len(health) == 2 and all(e["topic"] == "health" and e["kind"] == "alert" for e in health)
    assert [e["kind"] for e in all_events(client, topic="material-conflict")] == ["anomaly"]
    assert all_events(client, topic="verbal-cooperation") == []


def test_filter_by_min_score(client):
    items = all_events(client)
    scores = sorted({e["score"] for e in items})
    # cut halfway across the widest gap between displayed scores, so rounding to one decimal cannot matter
    lo, hi = max(zip(scores, scores[1:]), key=lambda p: p[1] - p[0])
    cut = (lo + hi) / 2
    got = all_events(client, min_score=cut)
    assert got and all(e["score"] >= cut for e in got)
    assert {e["id"] for e in got} == {e["id"] for e in items if e["score"] >= cut}
    assert len(got) < len(items)
    assert client.get("/api/events", params={"min_score": 100}).status_code == 200


def test_filter_by_since_hours_uses_last_seen(client):
    items = all_events(client)
    # the API clock is frozen at 2026-12-08T06:00:00Z
    for hours, cutoff in ((2, "2026-12-08T04:00:00Z"), (30, "2026-12-07T00:00:00Z"), (24 * 365, "2025-12-08T06:00:00Z")):
        want = {e["id"] for e in items if e["last_seen"] >= cutoff}
        assert {e["id"] for e in all_events(client, since_hours=hours)} == want, hours
    recent = all_events(client, since_hours=2)
    assert "anomaly" in {e["kind"] for e in recent} and all(e["last_seen"] >= "2026-12-08T04:00:00Z" for e in recent)
    assert len(recent) < len(items)


def test_filter_q_matches_titles_case_insensitively_and_literally(client):
    assert [e["kind"] for e in all_events(client, q="NIGERIA")] == ["anomaly"]
    assert [e["kind"] for e in all_events(client, q="coverage spike")] == ["anomaly"]
    assert all_events(client, q="no such words anywhere") == []
    assert all_events(client, q="%") == [] and all_events(client, q="_") == []      # wildcards are escaped


def test_filters_combine_with_and(client):
    assert all_events(client, kind="alert", country="NGA") == []
    assert len(all_events(client, kind="alert", topic="health")) == 2


# ------------------------------------------------------------------------- event detail

def test_event_detail_has_every_section_9_key(client):
    for summary in all_events(client):
        d = client.get(f"/api/events/{summary['id']}").json()
        assert set(d) == SUMMARY_KEYS | {"synthesis", "model_summary", "documents", "series", "indicators", "score_parts"}
        for k in SUMMARY_KEYS:
            assert d[k] == summary[k] or k in ("score", "data_label"), k
        assert d["synthesis"]["method"] == "computed-template" and d["synthesis"]["sentences"]
        assert d["model_summary"] is None                      # no key, setting off
        assert [x["n"] for x in d["documents"]] == list(range(1, len(d["documents"]) + 1))
        assert len(d["documents"]) == d["n_docs"]
        for doc in d["documents"]:
            assert set(doc) == DOC_KEYS
            assert doc["url"].startswith(("http://", "https://"))
            assert ISO_Z.match(doc["published_at"]) and ISO_Z.match(doc["fetched_at"])
        for s in d["synthesis"]["sentences"]:
            assert set(s) == {"text", "cites"} and s["cites"]
            assert all(1 <= c <= len(d["documents"]) for c in s["cites"]), s
        assert set(d["score_parts"]) == {"volume", "tone", "breadth", "recency"}


def test_event_detail_score_parts_follow_the_formula(client):
    import math
    for summary in all_events(client):
        d = client.get(f"/api/events/{summary['id']}").json()
        p = d["score_parts"]
        assert p["breadth"] == pytest.approx(0.2 * math.log(1 + d["n_domains"]), abs=0.001)
        assert p["volume"] == pytest.approx(0.25 * max(d["volume_z"] or 0.0, 0.0), abs=0.002)
        assert p["tone"] == pytest.approx(0.15 * max(-(d["tone_z"] or 0.0), 0.0), abs=0.002)
        assert 0.0 < p["recency"] <= 0.5


def test_anomaly_detail_carries_the_hourly_series(client):
    (a,) = all_events(client, kind="anomaly")
    d = client.get(f"/api/events/{a['id']}").json()
    series = d["series"]
    assert len(series) == 25
    assert all(set(s) == {"bucket", "n_articles", "n_events", "mean_tone", "is_current"} for s in series)
    assert [s["bucket"] for s in series] == sorted(s["bucket"] for s in series)
    current = [s for s in series if s["is_current"]]
    assert len(current) == 1 and current[0]["bucket"] == "2026-12-08T04" and current[0]["n_articles"] == 32
    counts = [s["n_articles"] for s in series[:-1]]
    assert counts == [0, 10] * 12                                       # empty complete hours are 0
    assert current[0]["mean_tone"] == -2.0
    assert {x["n"] for x in d["documents"]} == {1, 2, 3, 4}
    assert all(doc["title_derived"] is True and doc["data_label"] == "estimated" for doc in d["documents"])
    assert any("derived from URL text" in s["text"] for s in d["synthesis"]["sentences"])


def test_non_anomaly_events_have_an_empty_series(client):
    for e in all_events(client, kind="alert"):
        assert client.get(f"/api/events/{e['id']}").json()["series"] == []


def test_unknown_event_id_is_404_in_the_error_shape(client):
    err = assert_error(client.get("/api/events/999999"), 404, "not_found")
    assert "999999" in err["message"]
    assert_error(client.get(f"/api/events/{2**31 - 1}"), 404, "not_found")          # largest id the route accepts
    # ids that can never exist: the code answers 422 (path bounds) where the spec only promises 404 for unknown ids
    for impossible in ("0", "-1"):
        r = client.get(f"/api/events/{impossible}")
        assert r.status_code in (404, 422)
        assert_error(r, r.status_code)


@pytest.mark.parametrize("bad", ["abc", "1.5", "1;DROP TABLE events", "%27%20OR%201=1"])
def test_non_numeric_event_ids_are_422_not_500(client, bad):
    assert_error(client.get(f"/api/events/{bad}"), 422, "validation_error")


def test_an_absurdly_large_event_id_does_not_crash_the_server(client):
    from fastapi.testclient import TestClient
    # raise_server_exceptions=False: see what a real client would receive instead of the Python exception
    r = TestClient(client.app, base_url="http://127.0.0.1:8104", raise_server_exceptions=False).get("/api/events/99999999999999999999999")
    assert r.status_code in (404, 422), r.text
    assert_error(r, r.status_code)


# ------------------------------------------------------------------------------ export

def parse_csv(text):
    return list(csv.reader(io.StringIO(text)))


def test_csv_export_has_a_header_row_one_row_per_event_and_a_download_filename(client):
    r = client.get("/api/events/export", params={"format": "csv"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert re.fullmatch(r'attachment; filename="gi-events-\d{8}T\d{6}Z\.csv"', r.headers["content-disposition"])
    rows = parse_csv(r.text)
    header, body = rows[0], rows[1:]
    assert set(header) == SUMMARY_KEYS | {"source_urls"} and header[0] == "id"
    assert len(body) == client.get("/api/events", params={"limit": 1}).json()["total"]
    assert all(len(row) == len(header) for row in body)
    idx = {h: i for i, h in enumerate(header)}
    anomaly = next(row for row in body if row[idx["kind"]] == "anomaly")
    assert anomaly[idx["countries"]] == "NGA" and anomaly[idx["observed"]] == "32"
    urls = anomaly[idx["source_urls"]].split(" ")
    assert len(urls) == 4 and all(u.startswith("https://") for u in urls)


def test_csv_is_the_default_format_and_honours_the_event_filters(client):
    r = client.get("/api/events/export", params={"kind": "alert"})
    rows = parse_csv(r.text)
    assert len(rows) == 1 + 3 and {row[rows[0].index("kind")] for row in rows[1:]} == {"alert"}


def test_json_export_is_a_download_with_the_same_items(client):
    r = client.get("/api/events/export", params={"format": "json", "kind": "alert"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert re.fullmatch(r'attachment; filename="gi-events-\d{8}T\d{6}Z\.json"', r.headers["content-disposition"])
    body = json.loads(r.text)
    assert body["total"] == len(body["items"]) == 3 and ISO_Z.match(body["exported_at"])
    assert all(set(i) == SUMMARY_KEYS | {"source_urls"} for i in body["items"])


def test_export_rejects_unknown_formats(client):
    assert_error(client.get("/api/events/export", params={"format": "xml"}), 422, "validation_error")


def test_csv_export_neutralises_spreadsheet_formulas(client):
    with db.write_tx() as c:
        c.execute("INSERT INTO events(kind,key,title,countries_json,topic,first_seen,last_seen,score,n_docs,n_domains,updated_at) "
                  "VALUES ('alert','alert:test:evil','=HYPERLINK(\"http://evil\",\"x\")','[]','general',"
                  "'2026-12-08T05:00:00Z','2026-12-08T05:00:00Z',1.0,0,0,'2026-12-08T05:00:00Z')")
    rows = parse_csv(client.get("/api/events/export").text)
    titles = [row[rows[0].index("title")] for row in rows[1:]]
    evil = next(t for t in titles if "HYPERLINK" in t)
    assert evil.startswith("'=")


# --------------------------------------------------------------------------- documents

def test_documents_list_filters_and_bounds(client):
    body = client.get("/api/documents", params={"limit": 5}).json()
    assert set(body) == {"total", "items"} and len(body["items"]) == 5 and body["total"] > 5
    assert all(set(d) == DOC_KEYS - {"n"} for d in body["items"])
    pub = [d["published_at"] for d in client.get("/api/documents", params={"limit": 200}).json()["items"]]
    assert pub == sorted(pub, reverse=True)
    who = client.get("/api/documents", params={"source": "who"}).json()
    assert who["total"] == 2 and {d["source_key"] for d in who["items"]} == {"who"}
    ebola = client.get("/api/documents", params={"q": "Ebola"}).json()    # WHO notice + one UN News article
    assert ebola["total"] == 2 and {d["source_key"] for d in ebola["items"]} == {"who", "un_news"}
    assert client.get("/api/documents", params={"country": "COD"}).json()["total"] >= 1
    assert_error(client.get("/api/documents", params={"limit": 500}), 422)
    assert_error(client.get("/api/documents", params={"offset": -1}), 422)


# --------------------------------------------------------------------------- countries

def test_countries_summary_for_the_map(client):
    items = client.get("/api/countries").json()["items"]
    assert items
    for c in items:
        assert set(c) == {"iso3", "iso_num", "name", "n_events", "max_score", "max_volume_z"}
        assert re.fullmatch(r"\d{3}", c["iso_num"]) and c["n_events"] >= 1
    nga = next(c for c in items if c["iso3"] == "NGA")
    assert nga["iso_num"] == "566" and nga["name"] == "Nigeria" and nga["n_events"] == 1 and nga["max_volume_z"] == 3.64
    scores = [c["max_score"] for c in items]
    assert scores == sorted(scores, reverse=True)


def test_country_detail_has_indicators_series_and_events(client):
    d = client.get("/api/countries/nga").json()                      # lower case accepted
    assert d["iso3"] == "NGA" and d["name"] == "Nigeria"
    assert set(d["series"]) == {"1", "2", "3", "4"}
    quad4 = d["series"]["4"]
    assert quad4[-1] == {"bucket": "2026-12-08T04", "n_articles": 32, "n_events": 64, "mean_tone": -2.0}
    assert [e["kind"] for e in d["events"]] == ["anomaly"]
    usa = client.get("/api/countries/USA").json()
    by_code = {i["code"]: i for i in usa["indicators"]}
    assert set(by_code) == {"NY.GDP.MKTP.KD.ZG", "FP.CPI.TOTL.ZG", "SL.UEM.TOTL.ZS",
                            "TREASURY.AVG_RATE.BILLS", "TREASURY.AVG_RATE.NOTES"}
    gdp = by_code["NY.GDP.MKTP.KD.ZG"]
    assert set(gdp) == {"country", "code", "name", "period", "value", "unit", "source_name", "data_label"}
    assert (gdp["period"], gdp["source_name"], gdp["data_label"]) == ("2025", "World Bank indicators", "historical")
    assert gdp["value"] == pytest.approx(2.16138195623856)
    assert (by_code["TREASURY.AVG_RATE.BILLS"]["value"], by_code["TREASURY.AVG_RATE.BILLS"]["period"]) == (4.101, "2026-11-30")
    emu = client.get("/api/countries/EMU").json()
    assert emu["name"] == "Euro area" and emu["indicators"][0]["period"] == "2026-12-07" and emu["indicators"][0]["data_label"] == "delayed"


@pytest.mark.parametrize("code", ["ZZZ", "XX", "123", "%3Cscript%3E"])
def test_unknown_country_is_404(client, code):
    assert_error(client.get(f"/api/countries/{code}"), 404, "not_found")


# ---------------------------------------------------------------------------- settings

DEFAULTS = {"refresh_minutes": 15, "backfill_hours": 48, "z_threshold": 3.5, "cluster_threshold": 0.3, "model_summary": False,
            "model_key_present": False}


def test_settings_defaults_match_the_spec(client):
    s = client.get("/api/settings").json()
    assert {k: s[k] for k in DEFAULTS} == DEFAULTS
    implemented = {x["key"] for x in SOURCES if not x["needs_key"]}
    assert set(s["enabled_sources"]) == implemented and len(implemented) == 11
    assert set(s) == set(DEFAULTS) | {"enabled_sources"}


def test_put_settings_accepts_valid_values_and_persists_them(client):
    new = {"refresh_minutes": 30, "backfill_hours": 72, "z_threshold": 4.25, "cluster_threshold": 0.45,
           "enabled_sources": ["gdelt", "usgs"], "model_summary": True}
    r = client.put("/api/settings", json=new)
    assert r.status_code == 200
    assert {k: r.json()[k] for k in new} == new
    assert {k: client.get("/api/settings").json()[k] for k in new} == new
    # a partial update changes only what it names
    client.put("/api/settings", json={"refresh_minutes": 60})
    s = client.get("/api/settings").json()
    assert s["refresh_minutes"] == 60 and s["z_threshold"] == 4.25 and s["enabled_sources"] == ["gdelt", "usgs"]


def test_put_settings_empty_body_changes_nothing(client):
    before = client.get("/api/settings").json()
    assert client.put("/api/settings", json={}).json() == before


@pytest.mark.parametrize("body", [
    {"refresh_minutes": 5}, {"refresh_minutes": 240}, {"backfill_hours": 24}, {"backfill_hours": 168},
    {"z_threshold": 2.0}, {"z_threshold": 10.0}, {"cluster_threshold": 0.1}, {"cluster_threshold": 0.9},
    {"enabled_sources": []}, {"model_summary": False},
])
def test_settings_range_boundaries_are_accepted(client, body):
    assert client.put("/api/settings", json=body).status_code == 200


@pytest.mark.parametrize("body", [
    {"refresh_minutes": 4}, {"refresh_minutes": 241}, {"refresh_minutes": 0}, {"refresh_minutes": -15},
    {"backfill_hours": 23}, {"backfill_hours": 169},
    {"z_threshold": 1.9}, {"z_threshold": 10.1}, {"z_threshold": -3.5},
    {"cluster_threshold": 0.09}, {"cluster_threshold": 0.91}, {"cluster_threshold": 1.5},
    {"refresh_minutes": "15"}, {"refresh_minutes": 15.5}, {"refresh_minutes": True}, {"refresh_minutes": None, "z_threshold": "x"},
    {"model_summary": "yes"}, {"model_summary": 1},
    {"enabled_sources": ["nope"]}, {"enabled_sources": ["fred"]}, {"enabled_sources": ["gdelt", "gdelt"]},
    {"enabled_sources": "gdelt"}, {"enabled_sources": [1]},
    {"model_key_present": True}, {"unknown_key": 1},
])
def test_settings_out_of_range_or_malformed_values_are_422(client, body):
    before = client.get("/api/settings").json()
    assert_error(client.put("/api/settings", json=body), 422, "validation_error")
    assert client.get("/api/settings").json() == before                  # nothing was stored


def test_put_settings_rejects_non_json_bodies(client):
    r = client.put("/api/settings", content="refresh_minutes=30", headers={"content-type": "application/json"})
    assert_error(r, 422)


# ----------------------------------------------------------------------------- ingest

def test_post_ingest_is_202_then_429_within_a_minute(client):
    from app.scheduler import Scheduler
    sched = Scheduler()                                      # real rate limiter, thread never started: nothing is fetched
    client.app.state.scheduler = sched
    try:
        first = client.post("/api/ingest")
        assert first.status_code == 202 and first.json() == {"started": True}
        second = client.post("/api/ingest")
        err = assert_error(second, 429, "rate_limited")
        assert "try again" in err["message"]
        assert not sched.http.client.is_closed and sched._thread is None
    finally:
        sched.http.close()


def test_post_ingest_is_429_while_a_run_is_already_in_progress(client):
    from app.pipeline import STATE
    from app.scheduler import Scheduler
    sched = Scheduler()
    client.app.state.scheduler = sched
    try:
        STATE.update(running=True)
        assert_error(client.post("/api/ingest"), 429, "rate_limited")
    finally:
        STATE.update(running=False)
        sched.http.close()


def test_post_ingest_without_a_scheduler_is_503(client):
    assert client.app.state.scheduler is None                # GI_DISABLE_SCHEDULER=1 in the tests
    assert_error(client.post("/api/ingest"), 503, "scheduler_disabled")


# ----------------------------------------------------------------------------- sources

def test_sources_lists_every_source_and_marks_keyed_ones_needs_key(client):
    items = client.get("/api/sources").json()["items"]
    by_key = {i["key"]: i for i in items}
    assert [i["key"] for i in items] == [s["key"] for s in SOURCES] and len(items) == 14
    spec_keys = {"key", "name", "kind", "licence", "enabled", "needs_key", "key_present", "key_env", "unlocks", "status",
                 "last_fetch", "last_items", "last_error", "data_label", "homepage"}
    assert all(set(i) == spec_keys for i in items)
    expected_env = {"fred": "FRED_API_KEY", "acled": "ACLED_EMAIL, ACLED_TOKEN", "reliefweb": "RELIEFWEB_APPNAME"}
    for key, env in expected_env.items():
        s = by_key[key]
        assert s["status"] == "needs_key" and s["needs_key"] is True and s["enabled"] is False
        assert s["key_present"] is False and s["key_env"] == env
        assert isinstance(s["unlocks"], str) and len(s["unlocks"]) > 20
        assert s["last_fetch"] is None and s["data_label"] is None
    for key in set(by_key) - set(expected_env):
        s = by_key[key]
        assert s["needs_key"] is False and s["key_env"] is None and s["unlocks"] is None, key
        assert s["homepage"].startswith("https://")
        assert s["kind"] in {"events", "feed", "alerts", "indicators"}


def test_sources_status_reflects_the_recorded_run(client):
    by_key = {i["key"]: i for i in client.get("/api/sources").json()["items"]}
    for key in ("fed", "ecb_press", "boe", "un_news", "usgs", "gdacs", "who", "worldbank", "ecb_fx", "treasury", "gdelt"):
        s = by_key[key]
        assert s["status"] == "ok" and s["enabled"] is True, key
        assert s["last_error"] is None and ISO_Z.match(s["last_fetch"])
    assert by_key["fed"]["last_items"] == 20 and by_key["usgs"]["last_items"] == 13 and by_key["who"]["last_items"] == 2
    assert by_key["worldbank"]["data_label"] == "historical" and by_key["ecb_fx"]["data_label"] == "delayed"
    assert by_key["fed"]["data_label"] == "live"


def test_a_disabled_source_is_reported_as_disabled_and_a_failed_one_as_error(client):
    client.put("/api/settings", json={"enabled_sources": ["fed", "usgs"]})
    with db.write_tx() as c:
        c.execute("INSERT INTO fetch_log(source_key,started_at,finished_at,ok,http_status,items,error) "
                  "VALUES ('usgs','2026-12-08T05:59:00Z','2026-12-08T05:59:01Z',0,500,NULL,'HTTP 500')")
    by_key = {i["key"]: i for i in client.get("/api/sources").json()["items"]}
    assert by_key["boe"]["status"] == "disabled" and by_key["boe"]["enabled"] is False
    assert by_key["usgs"]["status"] == "error" and by_key["usgs"]["last_error"] == "HTTP 500"
    assert by_key["fed"]["status"] == "ok"


def test_a_key_in_the_environment_is_reported_as_present(seeded, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config
    from app.main import create_app
    import os
    monkeypatch.setenv("FRED_API_KEY", "test-value-not-a-real-key")
    config.set_config(config.load(env=dict(os.environ)))
    with TestClient(create_app(), base_url="http://127.0.0.1:8104") as c:
        fred = next(i for i in c.get("/api/sources").json()["items"] if i["key"] == "fred")
    assert fred["key_present"] is True and fred["status"] == "needs_key" and fred["enabled"] is False
    assert "test-value-not-a-real-key" not in json.dumps(fred)         # the value itself is never returned


# --------------------------------------------------------------------- general behaviour

def test_unknown_api_paths_and_wrong_methods_use_the_error_shape(client):
    assert_error(client.get("/api/does-not-exist"), 404, "not_found")
    assert_error(client.delete("/api/events"), 405, "method_not_allowed")
    assert_error(client.post("/api/health"), 405, "method_not_allowed")


def test_the_front_end_is_served_from_the_same_origin(client):
    r = client.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]


# ------------------------------------------------------------------ Host header check

@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.1:8104", "localhost", "localhost:8104", "LOCALHOST:8104", "[::1]:8104"])
def test_loopback_host_headers_are_served(client, host):
    assert client.get("/api/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("host", ["evil.example.com", "evil.example.com:8104", "127.0.0.1.evil.com", "localhost.evil.com",
                                  "169.254.169.254", "0.0.0.0", "", "testserver"])
def test_forged_host_headers_are_rejected_with_the_error_shape(client, host):
    r = client.get("/api/health", headers={"host": host})
    assert_error(r, 400, "bad_request")
    r = client.get("/", headers={"host": host})                    # the static front end is protected too
    assert r.status_code == 400


# ------------------------------------------------- freshness label for URL-derived clusters

def _cluster_with_docs(key: str, derived_flags: list[int]) -> int:
    with db.write_tx() as c:
        cur = c.execute("INSERT INTO events(kind,key,title,countries_json,topic,first_seen,last_seen,score,n_docs,n_domains,updated_at) "
                        "VALUES ('cluster',?,?,'[]','general','2026-12-08T05:00:00Z','2026-12-08T05:00:00Z',1.0,0,0,"
                        "'2026-12-08T05:00:00Z')", (key, f"Label probe {key}"))
        eid = cur.lastrowid
        for i, derived in enumerate(derived_flags):
            d = c.execute("INSERT INTO documents(source_key,url,canon_url,domain,title,title_derived,published_at,fetched_at) "
                          "VALUES ('un_news',?,?,?,?,?,'2026-12-08T04:00:00Z','2026-12-08T05:00:00Z')",
                          (f"https://p{eid}-{i}.example.org/a", f"https://p{eid}-{i}.example.org/a", f"p{eid}-{i}.example.org",
                           "A real headline", derived)).lastrowid
            c.execute("INSERT INTO event_docs(event_id,doc_id,rank) VALUES (?,?,?)", (eid, d, i))
    return eid


def test_cluster_whose_documents_all_have_derived_titles_is_labelled_estimated_everywhere(client):
    eid = _cluster_with_docs("cluster:test:all-derived", [1, 1])
    listed = next(e for e in all_events(client, q="Label probe cluster:test:all-derived") if e["id"] == eid)
    assert listed["data_label"] == "estimated"
    assert client.get(f"/api/events/{eid}").json()["data_label"] == "estimated"
    export = client.get("/api/events/export", params={"format": "json", "q": "all-derived"}).json()["items"]
    assert [e["data_label"] for e in export] == ["estimated"]


def test_cluster_with_at_least_one_real_title_keeps_the_source_freshness_label(client):
    eid = _cluster_with_docs("cluster:test:mixed", [1, 0])
    assert client.get(f"/api/events/{eid}").json()["data_label"] in {"live", "cached"}
