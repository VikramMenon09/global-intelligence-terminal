"""Configuration validation and database migrations."""
from __future__ import annotations

import os
import sqlite3

import pytest

from app import config, db


def load(**env):
    return config.load(env={**{k: v for k, v in os.environ.items()}, **env})


def test_defaults_match_the_spec():
    c = load()
    assert (c.port, c.host, c.refresh_minutes, c.backfill_hours) == (8104, "127.0.0.1", 15, 48)
    assert (c.z_threshold, c.cluster_threshold) == (3.5, 0.30)
    assert (c.min_baseline_hours, c.min_articles, c.min_domains) == (24, 5, 3)
    assert c.problems == () and c.disable_scheduler is True        # the test environment sets GI_DISABLE_SCHEDULER=1
    assert c.anthropic_api_key is None


@pytest.mark.parametrize("env, fragment", [
    ({"REFRESH_MINUTES": "4"}, "REFRESH_MINUTES"), ({"REFRESH_MINUTES": "241"}, "REFRESH_MINUTES"),
    ({"BACKFILL_HOURS": "23"}, "BACKFILL_HOURS"), ({"BACKFILL_HOURS": "169"}, "BACKFILL_HOURS"),
    ({"Z_THRESHOLD": "1.9"}, "Z_THRESHOLD"), ({"Z_THRESHOLD": "10.1"}, "Z_THRESHOLD"),
    ({"CLUSTER_THRESHOLD": "0.05"}, "CLUSTER_THRESHOLD"), ({"CLUSTER_THRESHOLD": "0.95"}, "CLUSTER_THRESHOLD"),
    ({"GI_PORT": "70000"}, "GI_PORT"), ({"GI_PORT": "abc"}, "GI_PORT"), ({"Z_THRESHOLD": "high"}, "Z_THRESHOLD"),
    ({"MIN_BASELINE_HOURS": "2"}, "MIN_BASELINE_HOURS"), ({"MIN_ARTICLES": "0"}, "MIN_ARTICLES"), ({"MIN_DOMAINS": "0"}, "MIN_DOMAINS"),
])
def test_out_of_range_environment_values_are_reported(env, fragment):
    assert any(fragment in p for p in load(**env).problems)


def test_blank_values_fall_back_to_defaults_and_the_boundaries_are_valid():
    assert load(REFRESH_MINUTES="").refresh_minutes == 15
    ok = load(REFRESH_MINUTES="5", BACKFILL_HOURS="168", Z_THRESHOLD="2", CLUSTER_THRESHOLD="0.9")
    assert ok.problems == ()


def test_init_db_is_idempotent_and_reaches_the_latest_version():
    assert db.schema_version() == db.LATEST_VERSION == 2
    assert db.init_db() == 2 and db.init_db() == 2
    rows = db.conn().execute("SELECT version FROM schema_version ORDER BY version").fetchall()
    assert [r["version"] for r in rows] == [1, 2]
    tables = {r["name"] for r in db.conn().execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"documents", "gdelt_slots", "gdelt_agg", "gdelt_doc_hits", "events", "event_docs", "indicators", "fetch_log",
            "settings", "schema_version", "gdelt_hour_domains"} <= tables


def test_canonical_url_is_unique_in_documents():
    with db.write_tx() as c:
        c.execute("INSERT INTO documents(source_key,url,canon_url,domain,title,published_at,fetched_at) VALUES "
                  "('x','https://a.b/1','https://a.b/1','a.b','t','2026-12-08T00:00:00Z','2026-12-08T00:00:00Z')")
    with pytest.raises(sqlite3.IntegrityError):
        with db.write_tx() as c:
            c.execute("INSERT INTO documents(source_key,url,canon_url,domain,title,published_at,fetched_at) VALUES "
                      "('x','https://a.b/1?utm=1','https://a.b/1','a.b','t','2026-12-08T00:00:00Z','2026-12-08T00:00:00Z')")


def test_a_failed_write_transaction_rolls_back():
    with pytest.raises(RuntimeError):
        with db.write_tx() as c:
            c.execute("INSERT INTO settings(key,value_json) VALUES ('probe','1')")
            raise RuntimeError("boom")
    assert db.conn().execute("SELECT COUNT(*) AS n FROM settings WHERE key='probe'").fetchone()["n"] == 0


def test_settings_round_trip_and_internal_keys_stay_private():
    db.put_settings({"refresh_minutes": 30})
    db.put_internal("_secret_state", {"x": 1})
    s = db.get_settings()
    assert s["refresh_minutes"] == 30 and "_secret_state" not in s
    assert db.get_internal("_secret_state") == {"x": 1}
    assert db.get_internal("_missing", "dflt") == "dflt"


def test_the_test_database_is_not_the_live_database():
    from app.config import ROOT
    assert str(db.db_path()).startswith(str(config.get().data_dir))
    assert ROOT / "data" not in db.db_path().parents
