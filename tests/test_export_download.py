"""GET /api/events/export as a download: headers, CSV/JSON agreement, round-tripping and formula neutralisation."""
from __future__ import annotations

import csv
import io
import json
import re

import pytest

from app import api, db
from tests.test_api import assert_error

COLUMNS = ["id", "kind", "title", "countries", "topic", "first_seen", "last_seen", "score", "volume_z", "tone_z",
           "observed", "baseline_median", "baseline_n", "n_docs", "n_domains", "data_label", "source_urls"]
EXPORT = "/api/events/export"


def parse_csv(text):
    return list(csv.reader(io.StringIO(text, newline="")))


def insert_event(key, title, *, kind="alert", score=10.0, countries="[]"):
    with db.write_tx() as c:
        c.execute("INSERT INTO events(kind,key,title,countries_json,topic,first_seen,last_seen,score,n_docs,n_domains,updated_at) "
                  "VALUES (?,?,?,?,'general','2026-12-08T05:00:00Z','2026-12-08T05:00:00Z',?,0,0,'2026-12-08T05:00:00Z')",
                  (kind, key, title, countries, score))


# ------------------------------------------------------------------ headers

def test_csv_download_has_attachment_filename_and_csv_content_type(client):
    r = client.get(EXPORT, params={"format": "csv"})
    assert r.status_code == 200
    assert re.fullmatch(r'attachment; filename="gi-events-\d{8}T\d{6}Z\.csv"', r.headers["content-disposition"])
    assert r.headers["content-type"] == "text/csv; charset=utf-8"


def test_json_download_has_attachment_filename_and_json_content_type(client):
    r = client.get(EXPORT, params={"format": "json"})
    assert r.status_code == 200
    assert re.fullmatch(r'attachment; filename="gi-events-\d{8}T\d{6}Z\.json"', r.headers["content-disposition"])
    assert r.headers["content-type"].startswith("application/json")


def test_filename_stamp_is_the_frozen_api_clock_in_utc(client):
    # the API clock is frozen at tests.helpers.NOW = 2026-12-08T06:00:00Z
    for fmt in ("csv", "json"):
        r = client.get(EXPORT, params={"format": fmt})
        assert r.headers["content-disposition"] == f'attachment; filename="gi-events-20261208T060000Z.{fmt}"'


# ------------------------------------------------------------------ shape and counts

def test_csv_header_row_is_exactly_the_17_documented_columns_in_order(client):
    header = parse_csv(client.get(EXPORT, params={"format": "csv"}).text)[0]
    assert header == COLUMNS and len(header) == 17


@pytest.mark.parametrize("filters", [
    {}, {"kind": "alert"}, {"kind": "anomaly"}, {"kind": "cluster"}, {"topic": "disaster"},
    {"country": "NGA"}, {"min_score": 30}, {"sort": "recent"}, {"q": "zzz-no-such-title"},
])
def test_csv_rows_json_items_and_api_total_agree_for_the_same_filters(client, filters):
    csv_rows = parse_csv(client.get(EXPORT, params={"format": "csv", **filters}).text)
    body = client.get(EXPORT, params={"format": "json", **filters}).json()
    total = client.get("/api/events", params={"limit": 1, **filters}).json()["total"]
    assert len(csv_rows) - 1 == len(body["items"]) == body["total"] == total
    assert [r[0] for r in csv_rows[1:]] == [str(i["id"]) for i in body["items"]]   # same rows, same order


def test_unfiltered_export_is_non_empty_and_below_the_export_cap(client):
    total = client.get("/api/events", params={"limit": 1}).json()["total"]
    assert 0 < total < api.EXPORT_MAX


def test_csv_with_no_matches_is_just_the_header(client):
    rows = parse_csv(client.get(EXPORT, params={"format": "csv", "q": "zzz-no-such-title"}).text)
    assert rows == [COLUMNS]


def test_csv_cells_match_the_json_values(client):
    items = client.get(EXPORT, params={"format": "json", "kind": "anomaly"}).json()["items"]
    rows = parse_csv(client.get(EXPORT, params={"format": "csv", "kind": "anomaly"}).text)
    assert items
    for item, row in zip(items, rows[1:]):
        cell = dict(zip(rows[0], row))
        assert cell["id"] == str(item["id"]) and cell["title"] == item["title"]
        assert cell["countries"] == ";".join(c["iso3"] for c in item["countries"])
        assert cell["source_urls"] == " ".join(item["source_urls"])
        assert float(cell["score"]) == item["score"] and cell["data_label"] == item["data_label"]


# ------------------------------------------------------------------ round-tripping and neutralising

def test_title_with_comma_quote_and_newline_round_trips_through_csv(client):
    nasty = 'He said, "stop"\nthen left'
    insert_event("alert:test:nasty", nasty)
    rows = parse_csv(client.get(EXPORT, params={"format": "csv", "q": "He said"}).text)
    assert len(rows) == 2 and all(len(r) == 17 for r in rows)
    assert dict(zip(rows[0], rows[1]))["title"] == nasty


def test_title_with_comma_quote_and_newline_round_trips_through_json(client):
    nasty = 'He said, "stop"\nthen left'
    insert_event("alert:test:nasty", nasty)
    items = client.get(EXPORT, params={"format": "json", "q": "He said"}).json()["items"]
    assert [i["title"] for i in items] == [nasty]


@pytest.mark.parametrize("lead", ["=", "+", "-", "@"])
def test_cells_starting_with_a_formula_character_are_neutralised(client, lead):
    evil = f"{lead}SUM(1+1)"
    insert_event("alert:test:formula", evil)
    rows = parse_csv(client.get(EXPORT, params={"format": "csv", "q": "SUM(1+1)"}).text)
    assert len(rows) == 2
    title = dict(zip(rows[0], rows[1]))["title"]
    assert title == "'" + evil and title[0] not in "=+-@"


def test_neutralising_does_not_alter_ordinary_titles(client):
    insert_event("alert:test:plain", "Ordinary title - with a dash = and @ inside")
    rows = parse_csv(client.get(EXPORT, params={"format": "csv", "q": "Ordinary title"}).text)
    assert dict(zip(rows[0], rows[1]))["title"] == "Ordinary title - with a dash = and @ inside"


# ------------------------------------------------------------------ errors

def test_unknown_format_returns_the_standard_error_shape(client):
    err = assert_error(client.get(EXPORT, params={"format": "xml"}), 422, "validation_error")
    assert "format" in err["message"].lower()
