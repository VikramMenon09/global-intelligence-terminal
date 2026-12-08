"""GDELT Events 2.0: slot arithmetic, parsing and aggregation against a recorded export (slot 20261208050000)."""
from __future__ import annotations

import csv
import io
import threading
import zipfile
from collections import defaultdict
from datetime import datetime, timezone

import pytest

from app import db
from app.detect.countries import fips_to_iso3
from app.pipeline import STATE, Pipeline
from app.sources import gdelt
from tests.helpers import GDELT_SLOT, NOW, Router, fixture_bytes, standard_router

UTC = timezone.utc
ZIP = fixture_bytes("gdelt_export_20261208050000.zip")


def raw_rows():
    """The recorded export read with nothing but csv/zipfile: 1026 tab-separated rows of 61 columns."""
    with zipfile.ZipFile(io.BytesIO(ZIP)) as z:
        text = z.read(z.namelist()[0]).decode("utf-8")
    return list(csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))


def count(fips, quad):
    """Independent aggregate of one (FIPS country, quad) series straight from the raw columns."""
    rs = [r for r in raw_rows() if r[53] == fips and r[29] == str(quad)]
    return {"n_events": len(rs), "n_urls": len({r[60] for r in rs}),
            "n_mentions": sum(int(float(r[31] or 0)) for r in rs), "tone_sum": sum(float(r[34] or 0) for r in rs)}


# ----------------------------------------------------------------------- slot arithmetic

def test_slot_string_round_trip():
    dt = datetime(2026, 12, 8, 5, 15, tzinfo=UTC)
    assert gdelt.slot_str(dt) == "20261208051500"
    assert gdelt.parse_slot("20261208051500") == dt


@pytest.mark.parametrize("now, slot", [
    (datetime(2026, 12, 8, 6, 7, 59, tzinfo=UTC), "20261208060000"),
    (datetime(2026, 12, 8, 6, 15, 0, tzinfo=UTC), "20261208061500"),
    (datetime(2026, 12, 8, 6, 44, 59, tzinfo=UTC), "20261208063000"),
    (datetime(2026, 12, 8, 6, 59, 59, tzinfo=UTC), "20261208064500"),
])
def test_floor_slot_rounds_down_to_a_quarter_hour(now, slot):
    assert gdelt.slot_str(gdelt.floor_slot(now)) == slot


def test_candidate_slots_are_newest_first_and_cover_the_requested_hours():
    slots = gdelt.candidate_slots(datetime(2026, 12, 8, 6, 7, tzinfo=UTC), 2)
    assert slots == ["20261208060000", "20261208054500", "20261208053000", "20261208051500",
                     "20261208050000", "20261208044500", "20261208043000", "20261208041500"]
    assert len(gdelt.candidate_slots(NOW, 48)) == 192


def test_bucket_and_slots_in_bucket_are_inverse():
    assert gdelt.bucket_of("20261208051500") == "2026-12-08T05"
    assert gdelt.slots_in_bucket("2026-12-08T05") == ["20261208050000", "20261208051500", "20261208053000", "20261208054500"]
    assert gdelt.bucket_of("20261231234500") == "2026-12-31T23"


def test_pointer_slot_reads_the_export_line_of_lastupdate_txt():
    assert gdelt.pointer_slot(fixture_bytes("gdelt_lastupdate.txt").decode()) == "20261208053000"
    assert gdelt.pointer_slot("") is None
    assert gdelt.pointer_slot("garbage line without fields") is None


# ----------------------------------------------------------------------- parsing

def test_parse_export_row_accounting_matches_a_raw_count():
    rows, stats = gdelt.parse_export(gdelt.read_zip(ZIP))
    raw = raw_rows()
    assert stats["rows_total"] == len(raw) == 1026
    assert stats["skipped_no_country"] == sum(1 for r in raw if not r[53].strip()) == 23
    known = [r for r in raw if r[53].strip() and fips_to_iso3(r[53]) and r[29] in "1234" and r[60].lower().startswith("http")]
    assert len(rows) == len(known)
    unknown = sum(1 for r in raw if r[53].strip() and not fips_to_iso3(r[53]))
    assert sum(stats["unknown_fips"].values()) == unknown


def test_parsed_rows_are_well_formed():
    rows, _ = gdelt.parse_export(gdelt.read_zip(ZIP))
    assert rows
    for r in rows:
        assert len(r.iso3) == 3 and r.quad in (1, 2, 3, 4) and r.url.startswith(("http://", "https://"))
        assert r.mentions >= 0


def test_fips_codes_are_translated_before_aggregation():
    rows, _ = gdelt.parse_export(gdelt.read_zip(ZIP))
    iso = {r.iso3 for r in rows}
    assert {"USA", "IND", "VNM", "NGA", "CHN", "ISR", "IRN"} <= iso      # US IN VM NI CH IS IR in the raw file
    assert "NI" not in iso and "IS" not in iso                           # raw FIPS codes must not leak through


def test_rows_with_malformed_urls_are_counted_and_skipped():
    good = raw_rows()[0]
    bad = good.copy(); bad[60] = "http://[abc/x"
    rows, stats = gdelt.parse_export("\n".join("\t".join(r) for r in (good, bad)))
    assert stats["rows_total"] == 2 and stats["skipped_bad_url"] == 1 and len(rows) <= 1


def test_short_or_malformed_rows_are_skipped_not_fatal():
    good = raw_rows()[0]
    short = "\t".join(good[:40])
    bad_quad = good.copy(); bad_quad[29] = "9"
    no_url = good.copy(); no_url[60] = "ftp://x"
    text = "\n".join(["\t".join(r) for r in (good, bad_quad, no_url)] + [short])
    rows, stats = gdelt.parse_export(text)
    assert stats["rows_total"] == 4
    assert len(rows) <= 1
    assert stats["skipped_other"] >= 2


@pytest.mark.parametrize("fips, iso3, quad, expected", [
    # counted from the raw export: rows / distinct URLs / sum of NumMentions / sum of AvgTone
    ("US", "USA", 1, {"n_events": 160, "n_urls": 63, "n_mentions": 769, "tone_sum": -139.078453}),
    ("IN", "IND", 1, {"n_events": 56, "n_urls": 17, "n_mentions": 494, "tone_sum": 92.619955}),
    ("VM", "VNM", 1, {"n_events": 43, "n_urls": 5, "n_mentions": 135, "tone_sum": 237.219652}),
    ("NI", "NGA", 1, {"n_events": 28, "n_urls": 5, "n_mentions": 162, "tone_sum": -24.041289}),
    ("US", "USA", 4, {"n_events": 52, "n_urls": 21, "n_mentions": 231, "tone_sum": -186.033655}),
])
def test_aggregate_totals_for_known_series(fips, iso3, quad, expected):
    # the literals above and the in-test recount must agree before the app is consulted
    recount = count(fips, quad)
    assert {k: (round(v, 6) if k == "tone_sum" else v) for k, v in recount.items()} == expected
    rows, _ = gdelt.parse_export(gdelt.read_zip(ZIP))
    aggs, groups, docs = gdelt.aggregate(rows)
    a = aggs[(iso3, quad)]
    assert a["n_events"] == expected["n_events"]
    assert a["n_urls"] == expected["n_urls"]
    assert a["n_mentions"] == expected["n_mentions"]
    assert a["tone_sum"] == pytest.approx(expected["tone_sum"], abs=1e-4)


def test_aggregate_is_consistent_with_the_rows():
    rows, _ = gdelt.parse_export(gdelt.read_zip(ZIP))
    aggs, groups, docs = gdelt.aggregate(rows)
    assert sum(a["n_events"] for a in aggs.values()) == len(rows)
    assert all(a["n_urls"] <= a["n_events"] for a in aggs.values())
    assert set(groups) == set(aggs)
    assert all(len(top) <= gdelt.TOP_URLS_PER_GROUP for top in groups.values())
    assert set(docs) == {r.url for r in rows}


def test_top_urls_are_the_three_most_mentioned_with_url_as_tiebreak():
    rows, _ = gdelt.parse_export(gdelt.read_zip(ZIP))
    _, groups, _ = gdelt.aggregate(rows)
    mentions = defaultdict(int)
    for r in raw_rows():
        if r[53] == "US" and r[29] == "1":
            mentions[r[60]] += int(float(r[31] or 0))
    expected = sorted(mentions.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    assert groups[("USA", 1)] == expected


def test_group_domains_counts_distinct_hosts_per_series():
    rows, _ = gdelt.parse_export(gdelt.read_zip(ZIP))
    domains = gdelt.group_domains(rows)
    from urllib.parse import urlsplit
    expected = {(urlsplit(r[60]).hostname or "").removeprefix("www.") for r in raw_rows() if r[53] == "VM" and r[29] == "1"}
    assert domains[("VNM", 1)] == expected


def test_read_zip_rejects_an_empty_archive():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w"):
        pass
    with pytest.raises(ValueError):
        gdelt.read_zip(buf.getvalue())
    with pytest.raises(zipfile.BadZipFile):
        gdelt.read_zip(b"not a zip")


# ------------------------------------------------------------------- storage via the pipeline

def pipe(make_http, router):
    return Pipeline(make_http(router), threading.Event())


def agg_row(bucket, iso3, quad):
    return db.conn().execute("SELECT * FROM gdelt_agg WHERE bucket=? AND country=? AND quad=?", (bucket, iso3, quad)).fetchone()


def test_process_slot_writes_the_hourly_totals_for_the_right_bucket(make_http):
    p = pipe(make_http, standard_router())
    assert p.process_slot(GDELT_SLOT, NOW) == "ok"
    for iso3, quad, n_events, n_urls, n_mentions in [("USA", 1, 160, 63, 769), ("IND", 1, 56, 17, 494),
                                                      ("VNM", 1, 43, 5, 135), ("USA", 4, 52, 21, 231)]:
        r = agg_row("2026-12-08T05", iso3, quad)
        assert (r["n_events"], r["n_urls"], r["n_mentions"]) == (n_events, n_urls, n_mentions), (iso3, quad)
    assert agg_row("2026-12-08T05", "USA", 1)["tone_sum"] == pytest.approx(-139.078453, abs=1e-4)
    assert db.conn().execute("SELECT COUNT(*) AS n FROM gdelt_agg WHERE bucket!='2026-12-08T05'").fetchone()["n"] == 0
    slot = db.conn().execute("SELECT * FROM gdelt_slots WHERE slot=?", (GDELT_SLOT,)).fetchone()
    assert slot["status"] == "ok" and slot["rows"] > 0


def test_process_slot_stores_top_documents_with_derived_titles_and_hits(make_http):
    p = pipe(make_http, standard_router())
    p.process_slot(GDELT_SLOT, NOW)
    docs = db.conn().execute("SELECT * FROM documents WHERE source_key='gdelt'").fetchall()
    assert docs and all(d["title_derived"] == 1 and d["published_at"] == "2026-12-08T05:00:00Z" for d in docs)
    hits = db.conn().execute("SELECT COUNT(*) AS n FROM gdelt_doc_hits").fetchone()["n"]
    assert hits >= len(docs)
    assert db.conn().execute("SELECT COUNT(*) AS n FROM gdelt_hour_domains WHERE bucket='2026-12-08T05'").fetchone()["n"] > 0


def test_processing_the_same_slot_twice_does_not_double_count(make_http):
    p = pipe(make_http, standard_router())
    p.process_slot(GDELT_SLOT, NOW)
    first = dict(agg_row("2026-12-08T05", "USA", 1))
    assert p.process_slot(GDELT_SLOT, NOW) == "ok"
    assert dict(agg_row("2026-12-08T05", "USA", 1)) == first


def test_two_slots_in_one_hour_add_up_and_a_url_in_both_counts_twice(make_http):
    # documented overcount (ARCHITECTURE.md section 4): the same file served for two slots doubles every total
    router = standard_router()
    router.add(gdelt.slot_url("20261208051500"), ZIP)
    p = pipe(make_http, router)
    p.process_slot("20261208050000", NOW)
    p.process_slot("20261208051500", NOW)
    r = agg_row("2026-12-08T05", "USA", 1)
    assert (r["n_events"], r["n_urls"], r["n_mentions"]) == (320, 126, 1538)


def test_slots_in_different_hours_land_in_different_buckets(make_http):
    router = standard_router()
    router.add(gdelt.slot_url("20261208044500"), ZIP)
    p = pipe(make_http, router)
    p.process_slot("20261208044500", NOW)
    assert agg_row("2026-12-08T04", "USA", 1)["n_events"] == 160
    assert agg_row("2026-12-08T05", "USA", 1) is None


def test_a_404_slot_means_not_published_yet_and_is_not_an_error(make_http):
    router = Router()                                    # everything 404
    p = pipe(make_http, router)
    recent = "20261208054500"                            # 15 minutes before NOW
    assert p.process_slot(recent, NOW) == "missing"
    assert recent not in p._missing                      # a fresh slot is retried next cycle
    assert db.conn().execute("SELECT COUNT(*) AS n FROM gdelt_slots").fetchone()["n"] == 0
    row = db.conn().execute("SELECT * FROM fetch_log WHERE source_key='gdelt'").fetchone()
    assert (row["ok"], row["http_status"]) == (0, 404)


def test_an_old_404_slot_is_remembered_and_not_requested_again(make_http):
    router = Router()
    p = pipe(make_http, router)
    old = "20261208010000"                               # 5 hours before NOW
    assert p.process_slot(old, NOW) == "missing"
    assert old in p._missing
    assert old not in p._slot_todo(48, NOW)


def test_a_server_error_slot_is_reported_as_error_and_stores_nothing(make_http):
    router = Router().add(gdelt.slot_url(GDELT_SLOT), b"oops", status=500)
    p = pipe(make_http, router)
    assert p.process_slot(GDELT_SLOT, NOW) == "error"
    assert db.conn().execute("SELECT COUNT(*) AS n FROM gdelt_slots").fetchone()["n"] == 0


def test_a_corrupt_zip_is_an_error_not_a_crash(make_http):
    router = Router().add(gdelt.slot_url(GDELT_SLOT), b"this is not a zip file")
    p = pipe(make_http, router)
    assert p.process_slot(GDELT_SLOT, NOW) == "error"
    row = db.conn().execute("SELECT * FROM fetch_log WHERE source_key='gdelt' ORDER BY id DESC").fetchone()
    assert row["ok"] == 0 and "parse error" in row["error"]


def test_a_cycle_where_every_gdelt_slot_is_404_still_succeeds(make_http, fixed_now):
    db.put_settings({"enabled_sources": ["gdelt"]})
    p = pipe(make_http, Router())
    assert p.run_cycle("test") is True
    snap = STATE.snapshot()
    assert snap["last_ok"] is True and snap["last_error"] is None and snap["running"] is False
    assert db.conn().execute("SELECT COUNT(*) AS n FROM gdelt_slots").fetchone()["n"] == 0


def test_a_cycle_stores_only_the_published_slot_and_never_refetches_it(make_http, fixed_now):
    db.put_settings({"enabled_sources": ["gdelt"]})
    router = standard_router()
    p = pipe(make_http, router)
    p.run_cycle("one")
    p.run_cycle("two")
    slots = [r["slot"] for r in db.conn().execute("SELECT slot FROM gdelt_slots WHERE status='ok'")]
    assert slots == [GDELT_SLOT]
    assert router.hits(gdelt.slot_url(GDELT_SLOT)) == 1
    assert agg_row("2026-12-08T05", "USA", 1)["n_events"] == 160
