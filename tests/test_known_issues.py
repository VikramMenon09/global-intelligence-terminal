"""Former known defects, written as the behaviour we want. Both are fixed; the tests stay as regression guards."""
from __future__ import annotations

import pytest

from app import db
from app.sources import gdacs
from tests.helpers import fixture_bytes


def test_event_displayed_as_50_is_returned_for_min_score_50(client):
    with db.write_tx() as c:
        c.execute("INSERT INTO events(kind,key,title,countries_json,topic,first_seen,last_seen,score,n_docs,n_domains,updated_at) "
                  "VALUES ('alert','alert:test:rounding','Rounding probe','[]','general','2026-12-08T05:00:00Z',"
                  "'2026-12-08T05:00:00Z',49.6,0,0,'2026-12-08T05:00:00Z')")
    probe = client.get("/api/events", params={"q": "Rounding probe"}).json()["items"][0]
    assert round(probe["score"]) == 50                      # what the list row displays (num(score, 0))
    got = client.get("/api/events", params={"min_score": 50, "q": "Rounding probe"}).json()
    assert got["total"] == 1 and [e["id"] for e in got["items"]] == [probe["id"]]


def test_min_score_still_excludes_a_score_clearly_below_the_cut(client):
    with db.write_tx() as c:
        c.execute("INSERT INTO events(kind,key,title,countries_json,topic,first_seen,last_seen,score,n_docs,n_domains,updated_at) "
                  "VALUES ('alert','alert:test:below','Below probe','[]','general','2026-12-08T05:00:00Z',"
                  "'2026-12-08T05:00:00Z',49.0,0,0,'2026-12-08T05:00:00Z')")
    assert client.get("/api/events", params={"min_score": 50, "q": "Below probe"}).json()["total"] == 0
    assert client.get("/api/events", params={"min_score": 49, "q": "Below probe"}).json()["total"] == 1


def _drought():
    docs = gdacs.parse(fixture_bytes("gdacs_trimmed.xml"))
    return next(d for d in docs if d.alert)


def test_gdacs_country_list_has_no_empty_entries():
    drought = _drought()
    assert drought.countries and all(c and len(c) == 3 for c in drought.countries)
    assert {"ABW", "BRA", "VEN"} <= set(drought.countries)


def test_gdacs_multi_country_title_has_no_empty_segments():
    title = _drought().title
    assert title.startswith("Drought is on going in")
    segments = [s.strip() for s in title.split(",")]
    assert all(segments), f"empty segment in title: {title!r}"
