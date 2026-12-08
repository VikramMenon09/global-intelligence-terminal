"""Ingest -> dedup -> cluster -> anomaly -> score -> synthesise, on a temporary database."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app import db
from app.detect.text import iso_z
from app.pipeline import Pipeline, complete_hours, store_docs
from app.sources import RawDoc
from tests.helpers import NOW, count_items_newer_than, seed_gdelt_hours, standard_router

UTC = timezone.utc
TARGET = "2026-12-08T04"           # newest complete hour in the seeded series


def q(sql, *args):
    return [dict(r) for r in db.conn().execute(sql, args)]


def one(sql, *args):
    return db.conn().execute(sql, args).fetchone()


def pipeline_only():
    return Pipeline(None, threading.Event())     # detect() never touches HTTP


# ---------------------------------------------------------------- storage

def raw(url, title="A title for the document", at=NOW, domain_url=None, **kw):
    return RawDoc(source_key="un_news", url=url, title=title, published_at=at, **kw)


def test_documents_with_the_same_canonical_url_are_stored_once():
    ids = store_docs([raw("https://www.example.com/a/?utm_source=x"), raw("HTTPS://example.com/a#top", title="Updated title")], NOW)
    assert len(ids) == 1
    rows = q("SELECT * FROM documents")
    assert len(rows) == 1
    assert rows[0]["canon_url"] == "https://example.com/a" and rows[0]["domain"] == "example.com"
    assert rows[0]["title"] == "Updated title"           # the later fetch refreshes the text
    again = store_docs([raw("https://example.com/a")], NOW + timedelta(hours=1))
    assert again == ids and one("SELECT COUNT(*) AS n FROM documents")["n"] == 1


# -------------------------------------------------------------- full ingest

def run_full(make_http, fixed_now):
    p = Pipeline(make_http(standard_router()), threading.Event())
    assert p.run_cycle("test") is True
    return p


def snapshot():
    return {
        "docs": q("SELECT canon_url FROM documents ORDER BY canon_url"),
        "events": q("SELECT key, kind, n_docs, n_domains, first_seen, last_seen FROM events ORDER BY key"),
        "event_docs": one("SELECT COUNT(*) AS n FROM event_docs")["n"],
        "agg": q("SELECT * FROM gdelt_agg ORDER BY bucket, country, quad"),
        "indicators": one("SELECT COUNT(*) AS n FROM indicators")["n"],
    }


def test_full_ingest_stores_documents_alerts_indicators_and_gdelt(make_http, fixed_now):
    run_full(make_http, fixed_now)
    by_source = {r["source_key"]: r["n"] for r in db.conn().execute("SELECT source_key, COUNT(*) AS n FROM documents GROUP BY source_key")}
    # feed items older than 30 days are pruned at the end of a cycle; expected counts come from the raw XML
    for key, fx in (("fed", "fed_rss.xml"), ("ecb_press", "ecb_rss.xml"), ("boe", "boe_rss.xml"), ("un_news", "un_news_rss.xml")):
        assert by_source[key] == count_items_newer_than(fx, fixed_now, 30), key
    assert by_source["usgs"] == 13 and by_source["gdacs"] == 4 and by_source["who"] == 2
    assert by_source["gdelt"] > 0
    # alerts: WHO x2 (published 2026-12-03/04, inside 14 days), GDACS Orange x1, USGS none (max M5.0)
    alerts = q("SELECT key FROM events WHERE kind='alert' ORDER BY key")
    assert [a["key"] for a in alerts] == ["alert:gdacs:DR1023877", "alert:who:2026-DON631", "alert:who:2026-DON632"]
    # indicators: world bank 3 codes x 3 USA rows, ECB 3 rows, Treasury 2 rows
    assert one("SELECT COUNT(*) AS n FROM indicators")["n"] == 9 + 3 + 2
    assert complete_hours(db.conn()) == []                 # one slot is not a complete hour -> no anomaly yet
    assert one("SELECT COUNT(*) AS n FROM events WHERE kind='anomaly'")["n"] == 0


def test_every_event_has_documents_valid_citations_and_consistent_counts(make_http, fixed_now):
    run_full(make_http, fixed_now)
    events = q("SELECT * FROM events")
    assert events
    for ev in events:
        docs = q("SELECT d.* FROM event_docs e JOIN documents d ON d.id=e.doc_id WHERE e.event_id=? ORDER BY e.rank", ev["id"])
        assert docs, f"event {ev['key']} has no documents"
        assert ev["n_docs"] == len(docs)
        if ev["kind"] != "anomaly":                       # anomalies carry the hour's distinct domains, not the sample's
            assert ev["n_domains"] == len({d["domain"] for d in docs})
        assert 0.0 <= ev["score"] <= 100.0
        syn = json.loads(ev["synthesis_json"])
        assert syn["method"] == "computed-template" and syn["sentences"]
        for s in syn["sentences"]:
            assert s["cites"] and all(1 <= c <= len(docs) for c in s["cites"]), (ev["key"], s)
        if ev["kind"] == "cluster":
            assert ev["n_docs"] >= 2 and ev["n_domains"] >= 2


def test_rerunning_the_whole_cycle_is_idempotent(make_http, fixed_now):
    p = run_full(make_http, fixed_now)
    before = snapshot()
    assert before["docs"] and before["events"]
    assert p.run_cycle("again") is True
    after = snapshot()
    assert after == before
    # and a brand-new pipeline instance over the same database changes nothing either
    Pipeline(make_http(standard_router()), threading.Event()).run_cycle("fresh instance")
    assert snapshot() == before


def test_detect_alone_can_be_repeated_without_duplicating_events(make_http, fixed_now):
    p = run_full(make_http, fixed_now)
    before = snapshot()
    for _ in range(3):
        p.detect(NOW)
    assert snapshot() == before


# ------------------------------------------------------------ dedup + clusters

def story(prefix, titles_domains, start=NOW - timedelta(hours=10)):
    return [RawDoc(source_key="un_news", url=f"https://{dom}/{prefix}/{i}", title=title, published_at=start + timedelta(minutes=20 * i),
                   summary="") for i, (title, dom) in enumerate(titles_domains)]


# titles share vocabulary (cosine well above 0.30) but are not near-duplicates (title Jaccard < 0.8):
#   {nigeria floods displace thousands} vs {thousands flee homes nigeria floods rise}: 3 / 7 = 0.43
FLOODS = [("Nigeria floods displace thousands", "bbc.com"), ("Thousands flee homes as Nigeria floods rise", "reuters.com"),
          ("Nigeria floods worsen, thousands displaced", "aljazeera.com")]
QUAKE = [("Strong earthquake strikes coastal Peru", "usgs.gov"), ("Earthquake strikes coastal Peru, buildings damaged", "elcomercio.pe")]


def test_detect_creates_cluster_events_and_marks_near_duplicates():
    docs = story("floods", FLOODS) + story("quake", QUAKE)
    # a syndicated copy: identical title to the first flood story, 3 hours later, other domain -> near-duplicate
    docs.append(RawDoc(source_key="un_news", url="https://yahoo.com/copy", title=FLOODS[0][0],
                       published_at=NOW - timedelta(hours=7), summary=""))
    # two similar stories from a single domain: must not become an event
    docs += story("local", [("Council approves harbour dredging budget", "town.gov"), ("Harbour dredging budget approved by council", "town.gov")])
    ids = store_docs(docs, NOW)
    pipeline_only().detect(NOW)
    first_flood = ids["https://bbc.com/floods/0"]
    copy = ids["https://yahoo.com/copy"]
    assert one("SELECT dup_of FROM documents WHERE id=?", copy)["dup_of"] == first_flood
    assert one("SELECT dup_of FROM documents WHERE id=?", first_flood)["dup_of"] is None
    events = q("SELECT * FROM events WHERE kind='cluster' ORDER BY key")
    assert len(events) == 2                                           # floods and quake; the one-domain pair is excluded
    members = {tuple(sorted(r["doc_id"] for r in q("SELECT doc_id FROM event_docs WHERE event_id=?", e["id"]))) for e in events}
    flood_ids = tuple(sorted(ids[f"https://{d}/floods/{i}"] for i, (_, d) in enumerate(FLOODS)))
    quake_ids = tuple(sorted(ids[f"https://{d}/quake/{i}"] for i, (_, d) in enumerate(QUAKE)))
    assert members == {flood_ids, quake_ids}                          # the duplicate copy is not a member
    flood_event = next(e for e in events if e["n_docs"] == 3)
    assert flood_event["key"] == f"cluster:{min(flood_ids)}"
    assert flood_event["n_domains"] == 3


def test_cluster_events_are_stable_across_reruns_and_drop_when_the_story_expires():
    ids = store_docs(story("floods", FLOODS), NOW)
    p = pipeline_only()
    p.detect(NOW)
    before = q("SELECT id, key, score FROM events")
    p.detect(NOW)
    assert q("SELECT id, key, score FROM events") == before
    # later, the documents fall outside the 72 h look-back: the cluster event disappears
    p.detect(NOW + timedelta(days=10))
    assert q("SELECT * FROM events WHERE kind='cluster'") == []
    assert len(ids) == 3


def test_cluster_event_score_follows_the_spec_formula():
    store_docs(story("floods", FLOODS, start=NOW - timedelta(hours=2)), NOW)
    pipeline_only().detect(NOW)
    ev = one("SELECT * FROM events WHERE kind='cluster'")
    # 3 domains; last document at NOW-2h+40min = NOW-80min -> age 1.3333 h
    # s = 0.2*ln(4) + 0.5*0.5**(1.3333/24) = 0.277259 + 0.5*0.962216 = 0.277259 + 0.481108 = 0.758367
    # score = 100 * (1 - e^-0.758367) = 53.16
    import math
    age = (NOW - datetime.strptime(ev["last_seen"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)).total_seconds() / 3600
    assert age == pytest.approx(1.3333, abs=1e-3)
    s = 0.2 * math.log(4) + 0.5 * 0.5 ** (age / 24)
    assert s == pytest.approx(0.75838, abs=1e-4)                       # 0.277259 + 0.481122
    assert ev["score"] == pytest.approx(100 * (1 - math.exp(-s)), abs=1e-6)
    assert ev["score"] == pytest.approx(53.16, abs=0.01)


# --------------------------------------------------------------- anomalies

# 24 baseline hours alternating 10 articles / no rows, oldest first -> 12 tens and 12 zeros:
#   median = (0 + 10) / 2 = 5 ; |x-5| = 5 for every value -> MAD 5 ; scale = max(1.4826*5, sqrt(5)) = 7.413
#   observed 32 -> volume_z = (32 - 5) / 7.413 = 3.64225
ALTERNATING = [None, 10] * 12


def anomaly_events():
    return q("SELECT * FROM events WHERE kind='anomaly'")


def test_anomaly_event_has_the_hand_computed_statistics_and_score():
    seed_gdelt_hours(TARGET, ALTERNATING, observed=32, n_domains=4)
    diag = pipeline_only().detect(NOW)
    (ev,) = anomaly_events()
    assert ev["key"] == f"anomaly:NGA:4:{TARGET}"
    assert ev["observed"] == 32 and ev["baseline_n"] == 24
    assert ev["baseline_median"] == 5.0                                # complete hours with no rows count as 0
    assert ev["volume_z"] == pytest.approx(3.64225, abs=1e-4)
    assert ev["tone_z"] == pytest.approx(0.0, abs=1e-9)                # tone -2.0 every hour: z = 0 / 0.5
    assert ev["title"] == "Material conflict coverage spike: Nigeria"
    assert ev["topic"] == "material-conflict" and ev["countries_json"] == '["NGA"]'
    assert ev["first_seen"] == "2026-12-08T04:00:00Z" and ev["last_seen"] == "2026-12-08T05:00:00Z"
    assert ev["n_docs"] == 4 and ev["n_domains"] == 4
    # s = 0.25*3.64225 + 0 + 0.2*ln(5) + 0.5*0.5**(1/24) = 0.910563 + 0.321888 + 0.485766 = 1.718217
    # score = 100*(1 - e^-1.718217) = 82.06
    assert ev["score"] == pytest.approx(82.06, abs=0.01)
    assert diag["anomalies"] == 1 and diag["baseline_hours"] == 24 and diag["bucket"] == TARGET


def test_anomaly_n_domains_and_score_use_the_hours_distinct_domains_not_the_stored_sample():
    seed_gdelt_hours(TARGET, ALTERNATING, observed=32, n_domains=4)
    with db.write_tx() as w:                                           # 6 more domains in the hour, no stored documents
        for i in range(6):
            w.execute("INSERT INTO gdelt_hour_domains(bucket,country,quad,domain) VALUES (?,?,?,?)",
                      (TARGET, "NGA", 4, f"extra{i}.example.net"))
    pipeline_only().detect(NOW)
    (ev,) = anomaly_events()
    assert ev["n_docs"] == 4 and ev["n_domains"] == 10
    # s = 0.910563 + 0.2*ln(11) + 0.485766 = 1.875767 -> score = 100*(1 - e^-1.875767) = 84.68
    assert ev["score"] == pytest.approx(84.68, abs=0.01)
    assert "from 10 distinct domains" in json.loads(ev["synthesis_json"])["sentences"][0]["text"]


def test_hours_with_a_missing_slot_are_excluded_from_the_baseline_not_counted_as_zero():
    # six hours inside the window have only 3 of 4 slots (and a huge count of 500); they must not enter the baseline
    seed_gdelt_hours(TARGET, ALTERNATING, partial_offsets={3, 7, 11, 15, 19, 23}, observed=32, n_domains=4)
    assert len(complete_hours(db.conn())) == 25                        # 24 baseline + target; the partial hours are absent
    pipeline_only().detect(NOW)
    (ev,) = anomaly_events()
    assert ev["baseline_n"] == 24
    assert ev["baseline_median"] == 5.0
    assert ev["volume_z"] == pytest.approx(3.64225, abs=1e-4)          # unchanged by the 500s


def test_no_anomaly_when_the_baseline_has_fewer_than_24_complete_hours():
    seed_gdelt_hours(TARGET, ALTERNATING[:23], observed=500, n_domains=5)
    diag = pipeline_only().detect(NOW)
    assert anomaly_events() == []
    assert "23 complete hours; 24 needed" in diag["note"]


def test_no_anomaly_below_five_articles():
    seed_gdelt_hours(TARGET, [None] * 24, observed=4, n_domains=4)     # z = 4 / 1 = 4.0 but only 4 articles
    diag = pipeline_only().detect(NOW)
    assert anomaly_events() == []
    assert diag["series_evaluated"] == 1 and diag["series_with_min_articles"] == 0


def test_no_anomaly_below_three_domains():
    seed_gdelt_hours(TARGET, [None] * 24, observed=30, n_domains=2)
    diag = pipeline_only().detect(NOW)
    assert anomaly_events() == []
    assert diag["series_with_min_articles"] == 1 and diag["series_with_min_domains"] == 0


def test_anomaly_raised_at_exactly_five_articles_and_three_domains():
    seed_gdelt_hours(TARGET, [None] * 24, observed=5, n_domains=3)     # z = 5.0
    pipeline_only().detect(NOW)
    (ev,) = anomaly_events()
    assert ev["volume_z"] == 5.0 and ev["observed"] == 5


def test_no_anomaly_when_z_is_below_the_threshold():
    seed_gdelt_hours(TARGET, [16] * 24, observed=28, n_domains=5)      # (28-16)/sqrt(16) = 3.0 < 3.5
    pipeline_only().detect(NOW)
    assert anomaly_events() == []


def test_a_tone_drop_alone_raises_a_tone_anomaly_with_a_different_title():
    # volume flat at 10 (z = 0); tones -2.2/-2.0/-1.8 -> scale floor 0.5; observed tone -4.0 -> tone_z = -4.0
    seed_gdelt_hours(TARGET, [10] * 24, observed=10, n_domains=4, tone=-2.0, target_tone=-4.0)
    # replace the flat -2.0 tone baseline with the spread one
    with db.write_tx() as c:
        rows = c.execute("SELECT bucket FROM gdelt_agg WHERE bucket<? ORDER BY bucket", (TARGET,)).fetchall()
        for i, r in enumerate(rows):
            t = (-2.2, -2.0, -1.8)[i // 8]
            c.execute("UPDATE gdelt_agg SET tone_sum = n_events * ? WHERE bucket=?", (t, r["bucket"]))
    pipeline_only().detect(NOW)
    (ev,) = anomaly_events()
    assert ev["volume_z"] == pytest.approx(0.0, abs=1e-9)
    assert ev["tone_z"] == pytest.approx(-4.0, abs=1e-6)
    assert ev["title"] == "Material conflict tone drop: Nigeria"


def test_anomaly_detection_is_idempotent_and_updates_in_place():
    seed_gdelt_hours(TARGET, ALTERNATING, observed=32, n_domains=4)
    p = pipeline_only()
    p.detect(NOW)
    first = anomaly_events()
    p.detect(NOW)
    assert anomaly_events() == first
    assert one("SELECT COUNT(*) AS n FROM event_docs")["n"] == 4


def test_scores_decay_with_age_when_detection_reruns_later():
    seed_gdelt_hours(TARGET, ALTERNATING, observed=32, n_domains=4)
    p = pipeline_only()
    p.detect(NOW)
    fresh = anomaly_events()[0]["score"]
    p.detect(NOW + timedelta(hours=48))
    stale = anomaly_events()
    assert stale and stale[0]["score"] < fresh
    # 49 h after last_seen: s = 0.910563 + 0.321888 + 0.5*0.5**(49/24) = 1.232451 + 0.121 = 1.3535 -> 74.1
    assert stale[0]["score"] == pytest.approx(100 * (1 - 2.718281828 ** -(0.910563 + 0.321888 + 0.5 * 0.5 ** (49 / 24))), abs=0.05)
