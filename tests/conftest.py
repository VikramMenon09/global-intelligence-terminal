"""Test isolation: temp database, no scheduler, no keys, no network, instant retry back-off."""
from __future__ import annotations

import os
import threading

import httpx
import pytest

from app import config, db, http as http_mod, pipeline

_CLEAR_ENV = [
    "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "FRED_API_KEY", "ACLED_EMAIL", "ACLED_TOKEN", "RELIEFWEB_APPNAME",
    "GI_PORT", "GI_HOST", "GI_ALLOW_NON_LOOPBACK", "REFRESH_MINUTES", "BACKFILL_HOURS", "Z_THRESHOLD",
    "CLUSTER_THRESHOLD", "MIN_BASELINE_HOURS", "MIN_ARTICLES", "MIN_DOMAINS",
]


# The app rejects Host headers that are not loopback (DNS-rebinding defence), so tests talk to it as a local browser would.
LOCAL = "http://127.0.0.1:8104"


class NetworkBlocked(AssertionError):
    pass


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own SQLite file and a config that cannot touch data/ or the network."""
    for name in _CLEAR_ENV:
        monkeypatch.delenv(name, raising=False)
    data_dir = tmp_path / "data"
    monkeypatch.setenv("GI_DATA_DIR", str(data_dir))
    monkeypatch.setenv("GI_DISABLE_SCHEDULER", "1")
    # explicit env => the project's .env file is never read
    config.set_config(config.load(env=dict(os.environ)))
    db.set_path(data_dir / "gi.sqlite")
    db.init_db()
    monkeypatch.setattr(http_mod, "BACKOFF_SECONDS", (0.0, 0.0))

    def blocked(self, request):  # real sockets are never opened; MockTransport is unaffected
        raise NetworkBlocked(f"test tried to use the network: {request.url}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)
    pipeline.STATE.update(running=False, phase="idle", progress=0.0, message="", last_run=None,
                          next_run=None, last_ok=None, last_error=None)
    yield
    db.close_thread_connection()
    db.set_path(None)
    config.set_config(None)


@pytest.fixture
def make_http():
    """Build an HttpClient whose transport is a MockTransport around `handler`."""
    made = []

    def _make(handler):
        client = http_mod.HttpClient(stop_event=threading.Event(), transport=httpx.MockTransport(handler))
        made.append(client)
        return client

    yield _make
    for c in made:
        c.close()


@pytest.fixture
def fixed_now(monkeypatch):
    """Freeze the pipeline clock just after the recorded GDELT slot."""
    from tests.helpers import NOW
    monkeypatch.setattr(pipeline, "utcnow", lambda: NOW)
    return NOW


# ------------------------------------------------------------------ seeded database + API client

@pytest.fixture(scope="session")
def _seed_template(tmp_path_factory):
    """Holds the path of the seeded database once it has been built (built lazily, once per session)."""
    return {"dir": tmp_path_factory.mktemp("seed"), "path": None}


@pytest.fixture
def seeded(_seed_template, tmp_path, monkeypatch):
    """The temp database filled by a full recorded-payload cycle plus one synthetic GDELT anomaly series.

    Built once per session, then copied into each test's private data directory.
    """
    import shutil
    import threading

    from tests.helpers import NOW, seed_gdelt_hours, standard_router

    target = db.db_path()
    if _seed_template["path"] is None:
        monkeypatch.setattr(pipeline, "utcnow", lambda: NOW)
        client = http_mod.HttpClient(stop_event=threading.Event(), transport=httpx.MockTransport(standard_router()))
        try:
            pipe = pipeline.Pipeline(client, threading.Event())
            assert pipe.run_cycle("seed")
            # 24 baseline hours alternating 10 / no rows, then 32 distinct articles from 4 domains (z = 3.64)
            seed_gdelt_hours("2026-12-08T04", [None, 10] * 12, observed=32, n_domains=4)
            pipe.detect(NOW)
        finally:
            client.close()
        db.conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.close_thread_connection()
        saved = _seed_template["dir"] / "seed.sqlite"
        shutil.copy(target, saved)
        _seed_template["path"] = saved
    else:
        db.close_thread_connection()
        for suffix in ("", "-wal", "-shm"):
            (target.parent / (target.name + suffix)).unlink(missing_ok=True)
        shutil.copy(_seed_template["path"], target)
    return target


@pytest.fixture
def client(seeded, monkeypatch):
    """FastAPI TestClient over the seeded temp database; the API clock is frozen at the seed time."""
    from fastapi.testclient import TestClient

    from app import api
    from app.main import create_app
    from tests.helpers import NOW

    monkeypatch.setattr(api, "utcnow", lambda: NOW)
    with TestClient(create_app(), base_url=LOCAL) as c:
        yield c


@pytest.fixture
def empty_client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app(), base_url=LOCAL) as c:
        yield c
