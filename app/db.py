"""SQLite access: one connection per thread (WAL), numbered migrations, settings."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from . import config

# Serialises write transactions across threads (SQLite is single-writer).
WRITE_LOCK = threading.RLock()

_local = threading.local()
_path_override: Path | None = None

MIGRATIONS: list[tuple[int, str]] = [
    (1, """
    CREATE TABLE documents(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_key TEXT NOT NULL,
        url TEXT NOT NULL,
        canon_url TEXT NOT NULL UNIQUE,
        domain TEXT NOT NULL,
        title TEXT NOT NULL,
        title_derived INTEGER NOT NULL DEFAULT 0,
        summary TEXT,
        published_at TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        countries_json TEXT NOT NULL DEFAULT '[]',
        lat REAL,
        lon REAL,
        tone REAL,
        dup_of INTEGER
    );
    CREATE INDEX idx_documents_published ON documents(published_at);
    CREATE INDEX idx_documents_source ON documents(source_key, published_at);
    CREATE TABLE gdelt_slots(
        slot TEXT PRIMARY KEY,
        status TEXT NOT NULL,
        rows INTEGER,
        fetched_at TEXT
    );
    CREATE TABLE gdelt_agg(
        bucket TEXT NOT NULL,
        country TEXT NOT NULL,
        quad INTEGER NOT NULL,
        n_events INTEGER NOT NULL,
        n_mentions INTEGER NOT NULL,
        n_urls INTEGER NOT NULL,
        tone_sum REAL NOT NULL,
        goldstein_sum REAL NOT NULL,
        PRIMARY KEY(bucket, country, quad)
    );
    CREATE TABLE gdelt_doc_hits(
        doc_id INTEGER NOT NULL,
        bucket TEXT NOT NULL,
        country TEXT NOT NULL,
        quad INTEGER NOT NULL,
        n_mentions INTEGER NOT NULL,
        PRIMARY KEY(doc_id, bucket, country, quad)
    );
    CREATE INDEX idx_hits_series ON gdelt_doc_hits(bucket, country, quad, n_mentions);
    CREATE TABLE events(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        key TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        countries_json TEXT NOT NULL DEFAULT '[]',
        topic TEXT NOT NULL,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        score REAL NOT NULL DEFAULT 0,
        volume_z REAL,
        tone_z REAL,
        observed INTEGER,
        baseline_median REAL,
        baseline_n INTEGER,
        n_docs INTEGER NOT NULL DEFAULT 0,
        n_domains INTEGER NOT NULL DEFAULT 0,
        synthesis_json TEXT,
        synthesis_method TEXT,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX idx_events_kind ON events(kind, last_seen);
    CREATE INDEX idx_events_score ON events(score);
    CREATE TABLE event_docs(
        event_id INTEGER NOT NULL,
        doc_id INTEGER NOT NULL,
        rank INTEGER NOT NULL,
        PRIMARY KEY(event_id, doc_id)
    );
    CREATE INDEX idx_event_docs_doc ON event_docs(doc_id);
    CREATE TABLE indicators(
        country TEXT NOT NULL,
        code TEXT NOT NULL,
        name TEXT NOT NULL,
        period TEXT NOT NULL,
        value REAL NOT NULL,
        unit TEXT,
        source_key TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY(country, code, period)
    );
    CREATE TABLE fetch_log(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_key TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        ok INTEGER NOT NULL DEFAULT 0,
        http_status INTEGER,
        items INTEGER,
        error TEXT
    );
    CREATE INDEX idx_fetch_log_source ON fetch_log(source_key, id);
    CREATE TABLE settings(
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    );
    CREATE TABLE schema_version(
        version INTEGER NOT NULL
    );
    -- additive: cache for the optional model summary (not part of the core model)
    CREATE TABLE model_summaries(
        event_id INTEGER PRIMARY KEY,
        event_updated_at TEXT NOT NULL,
        model TEXT NOT NULL,
        summary_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """),
    (2, """
    -- ADR-04-002: anomalies now count distinct articles and need >= 3 domains.
    -- Anomaly events and the GDELT cache computed the old way are derived data: drop and refetch.
    DELETE FROM event_docs WHERE event_id IN (SELECT id FROM events WHERE kind='anomaly');
    DELETE FROM model_summaries WHERE event_id IN (SELECT id FROM events WHERE kind='anomaly');
    DELETE FROM events WHERE kind='anomaly';
    DELETE FROM gdelt_doc_hits;
    DELETE FROM gdelt_agg;
    DELETE FROM gdelt_slots;
    CREATE TABLE gdelt_hour_domains(
        bucket TEXT NOT NULL,
        country TEXT NOT NULL,
        quad INTEGER NOT NULL,
        domain TEXT NOT NULL,
        PRIMARY KEY(bucket, country, quad, domain)
    );
    """),
]

LATEST_VERSION = MIGRATIONS[-1][0]


def set_path(path: Path | str | None) -> None:
    """Point the module at a specific DB file (tests). Drops this thread's cached connection."""
    global _path_override
    _path_override = Path(path) if path else None
    close_thread_connection()


def db_path() -> Path:
    return _path_override or config.get().db_path


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None)  # autocommit; explicit tx below
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def conn() -> sqlite3.Connection:
    """The calling thread's connection (created on first use)."""
    path = db_path()
    cache = getattr(_local, "conns", None)
    if cache is None:
        cache = _local.conns = {}
    c = cache.get(str(path))
    if c is None:
        c = cache[str(path)] = _connect(path)
    return c


def close_thread_connection() -> None:
    cache = getattr(_local, "conns", None)
    if cache:
        for c in cache.values():
            try:
                c.close()
            except sqlite3.Error:
                pass
        cache.clear()


@contextmanager
def write_tx():
    """Serialised write transaction on this thread's connection."""
    c = conn()
    with WRITE_LOCK:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            c.execute("ROLLBACK")
            raise
        else:
            c.execute("COMMIT")


def schema_version(c: sqlite3.Connection | None = None) -> int:
    c = c or conn()
    try:
        row = c.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row["v"] or 0)


def init_db() -> int:
    """Apply any pending migrations in order. Returns the schema version."""
    c = conn()
    current = schema_version(c)
    for version, sql in MIGRATIONS:
        if version <= current:
            continue
        with WRITE_LOCK:
            c.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _split_statements(sql):
                    c.execute(stmt)
                c.execute("INSERT INTO schema_version(version) VALUES (?)", (version,))
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")
    return schema_version(c)


def _split_statements(script: str) -> list[str]:
    # No statement in our migrations contains a literal ';' inside a string.
    stmts = []
    for part in script.split(";"):
        lines = [ln for ln in part.splitlines() if not ln.strip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if stmt:
            stmts.append(stmt)
    return stmts


def integrity_ok() -> tuple[bool, str]:
    row = conn().execute("PRAGMA integrity_check").fetchone()
    msg = row[0]
    return msg == "ok", msg


# ----------------------------------------------------------------- settings

def default_settings() -> dict:
    from .sources import ENABLED_BY_DEFAULT

    cfg = config.get()
    return {
        "refresh_minutes": cfg.refresh_minutes,
        "backfill_hours": cfg.backfill_hours,
        "z_threshold": cfg.z_threshold,
        "cluster_threshold": cfg.cluster_threshold,
        "enabled_sources": list(ENABLED_BY_DEFAULT),
        "model_summary": False,
    }


def get_settings() -> dict:
    """Stored settings merged over the defaults (public keys only)."""
    out = default_settings()
    for row in conn().execute("SELECT key, value_json FROM settings WHERE key NOT LIKE '\\_%' ESCAPE '\\'"):
        if row["key"] in out:
            try:
                out[row["key"]] = json.loads(row["value_json"])
            except ValueError:
                pass
    return out


def put_settings(values: dict) -> None:
    with write_tx() as c:
        for k, v in values.items():
            c.execute(
                "INSERT INTO settings(key, value_json) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                (k, json.dumps(v)),
            )


def get_internal(key: str, default=None):
    row = conn().execute("SELECT value_json FROM settings WHERE key = ?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["value_json"])
    except ValueError:
        return default


def put_internal(key: str, value) -> None:
    put_settings({key: value})
