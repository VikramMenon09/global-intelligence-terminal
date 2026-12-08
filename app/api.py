"""HTTP API (prefix /api). Response shapes follow ARCHITECTURE.md section 9."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import VERSION, config, db
from .detect import anomaly, llm
from .detect.countries import ISO3_INFO, country_name, iso_numeric
from .detect.text import iso_z, parse_iso_z
from .pipeline import STATE, complete_hours, utcnow
from .sources import IMPLEMENTED, SOURCE_BY_KEY, SOURCES

router = APIRouter(prefix="/api")

MAX_LIMIT = 200
EXPORT_MAX = 5000


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


# ------------------------------------------------------------------- helpers

def _freshness(c, now: datetime) -> dict[str, str | None]:
    """Last successful fetch time per source key."""
    return {r["source_key"]: r["t"] for r in c.execute(
        "SELECT source_key, MAX(finished_at) AS t FROM fetch_log WHERE ok=1 GROUP BY source_key")}


def _label(source_key: str, last_ok: dict, now: datetime, refresh_minutes: int) -> str | None:
    src = SOURCE_BY_KEY.get(source_key)
    if not src or src["label"] is None:
        return None
    if src["label"] != "live":
        return src["label"]
    t = last_ok.get(source_key)
    if t and now - parse_iso_z(t) <= timedelta(minutes=2 * refresh_minutes):
        return "live"
    return "cached"


class Ctx:
    """Per-request lookups shared by the serialisers."""

    def __init__(self):
        self.c = db.conn()
        self.now = utcnow()
        self.settings = db.get_settings()
        self.last_ok = _freshness(self.c, self.now)

    def label(self, source_key: str) -> str | None:
        return _label(source_key, self.last_ok, self.now, self.settings["refresh_minutes"])


def _countries(iso_list: list[str]) -> list[dict]:
    return [{"iso3": i, "name": country_name(i)} for i in iso_list]


def event_summary(r, ctx: Ctx) -> dict:
    kind = r["kind"]
    if kind == "anomaly":
        label = ctx.label("gdelt")
    elif kind == "alert":
        label = ctx.label(r["key"].split(":")[1])
    else:
        srcs = [x["source_key"] for x in ctx.c.execute(
            "SELECT DISTINCT d.source_key FROM event_docs e JOIN documents d ON d.id=e.doc_id WHERE e.event_id=?",
            (r["id"],))]
        labels = {ctx.label(s) for s in srcs}
        label = "live" if labels == {"live"} else "cached"
        if ctx.c.execute("SELECT 1 FROM event_docs e JOIN documents d ON d.id=e.doc_id WHERE e.event_id=? "
                         "AND d.title_derived=0 LIMIT 1", (r["id"],)).fetchone() is None:
            label = "estimated"   # every title behind the event is a URL-derived guess
    return {
        "id": r["id"], "kind": kind, "title": r["title"],
        "countries": _countries(json.loads(r["countries_json"])),
        "topic": r["topic"], "first_seen": r["first_seen"], "last_seen": r["last_seen"],
        "score": round(r["score"], 1),
        "volume_z": None if r["volume_z"] is None else round(r["volume_z"], 2),
        "tone_z": None if r["tone_z"] is None else round(r["tone_z"], 2),
        "observed": r["observed"],
        "baseline_median": None if r["baseline_median"] is None else round(r["baseline_median"], 2),
        "baseline_n": r["baseline_n"],
        "n_docs": r["n_docs"], "n_domains": r["n_domains"], "data_label": label,
    }


def doc_object(r, ctx: Ctx, n: int | None = None) -> dict:
    src = SOURCE_BY_KEY.get(r["source_key"], {})
    d = {}
    if n is not None:
        d["n"] = n
    d.update({
        "id": r["id"], "title": r["title"], "title_derived": bool(r["title_derived"]), "url": r["url"],
        "domain": r["domain"], "source_key": r["source_key"], "source_name": src.get("name", r["source_key"]),
        "published_at": r["published_at"], "fetched_at": r["fetched_at"],
        "tone": None if r["tone"] is None else round(r["tone"], 2),
        "data_label": "estimated" if r["title_derived"] else ctx.label(r["source_key"]),
    })
    return d


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _event_where(kind, country, topic, q, since_hours, min_score) -> tuple[str, list]:
    where, args = [], []
    if kind:
        where.append("kind=?"); args.append(kind)
    if country:
        where.append("EXISTS (SELECT 1 FROM json_each(events.countries_json) WHERE value=?)"); args.append(country.upper())
    if topic:
        where.append("topic=?"); args.append(topic)
    if q:
        where.append("title LIKE ? ESCAPE '\\'"); args.append(_like(q))
    if since_hours is not None:
        where.append("last_seen>=?"); args.append(iso_z(utcnow() - timedelta(hours=since_hours)))
    if min_score is not None:
        where.append("ROUND(score)>=?"); args.append(min_score)  # the UI shows whole numbers
    return (" WHERE " + " AND ".join(where)) if where else "", args


def _order(sort: str) -> str:
    return " ORDER BY last_seen DESC, id DESC" if sort == "recent" else " ORDER BY score DESC, id DESC"


Kind = Literal["anomaly", "cluster", "alert"]
Sort = Literal["score", "recent"]


# --------------------------------------------------------------------- health

@router.get("/health")
def health():
    c = db.conn()
    ctx = Ctx()
    counts = {t: c.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"] for t in ("documents", "events", "indicators")}
    last_fetch = {r["source_key"]: r["t"] for r in c.execute(
        "SELECT source_key, MAX(finished_at) AS t FROM fetch_log WHERE ok=1 AND source_key!='gdelt-pointer' GROUP BY source_key")}
    return {
        "status": "ok", "version": VERSION, "schema_version": db.schema_version(c), "counts": counts,
        "ingest": STATE.snapshot(),
        "baseline_hours": max(len(complete_hours(c)) - 1, 0),
        "last_fetch": last_fetch,
        "detection": db.get_internal("_detection"),
        "unknown_fips": db.get_internal("_unknown_fips", {}),
        "server_time": iso_z(ctx.now),
    }


# --------------------------------------------------------------------- events

@router.get("/events/export")
def export_events(
    format: Literal["csv", "json"] = "csv",
    kind: Kind | None = None, country: str | None = None, topic: str | None = None,
    q: str | None = Query(None, max_length=200), since_hours: Annotated[float | None, Query(gt=0, le=24 * 365)] = None,
    min_score: Annotated[float | None, Query(ge=0, le=100)] = None, sort: Sort = "score",
):
    ctx = Ctx()
    where, args = _event_where(kind, country, topic, q, since_hours, min_score)
    rows = ctx.c.execute(f"SELECT * FROM events{where}{_order(sort)} LIMIT ?", args + [EXPORT_MAX]).fetchall()
    items = []
    for r in rows:
        s = event_summary(r, ctx)
        urls = [x["url"] for x in ctx.c.execute(
            "SELECT d.url FROM event_docs e JOIN documents d ON d.id=e.doc_id WHERE e.event_id=? ORDER BY e.rank", (r["id"],))]
        s["source_urls"] = urls
        items.append(s)
    stamp = ctx.now.strftime("%Y%m%dT%H%M%SZ")
    if format == "json":
        body = json.dumps({"exported_at": iso_z(ctx.now), "total": len(items), "items": items}, indent=2)
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="gi-events-{stamp}.json"'})
    cols = ["id", "kind", "title", "countries", "topic", "first_seen", "last_seen", "score", "volume_z", "tone_z",
            "observed", "baseline_median", "baseline_n", "n_docs", "n_domains", "data_label", "source_urls"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for s in items:
        row = dict(s)
        row["countries"] = ";".join(c["iso3"] for c in s["countries"])
        row["source_urls"] = " ".join(s["source_urls"])
        w.writerow([_csv_safe(row.get(k)) for k in cols])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="gi-events-{stamp}.csv"'})


def _csv_safe(v):
    """Neutralise spreadsheet formula injection in text cells."""
    if v is None:
        return ""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


@router.get("/events")
def list_events(
    kind: Kind | None = None, country: str | None = None, topic: str | None = None,
    q: str | None = Query(None, max_length=200), since_hours: Annotated[float | None, Query(gt=0, le=24 * 365)] = None,
    min_score: Annotated[float | None, Query(ge=0, le=100)] = None, sort: Sort = "score",
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
):
    ctx = Ctx()
    where, args = _event_where(kind, country, topic, q, since_hours, min_score)
    total = ctx.c.execute(f"SELECT COUNT(*) AS n FROM events{where}", args).fetchone()["n"]
    rows = ctx.c.execute(f"SELECT * FROM events{where}{_order(sort)} LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    return {"total": total, "items": [event_summary(r, ctx) for r in rows]}


def _series(c, iso3: str, quad: int, hours: list[str]) -> list[dict]:
    if not hours:
        return []
    by = {r["bucket"]: r for r in c.execute(
        "SELECT bucket,n_events,n_urls,tone_sum FROM gdelt_agg WHERE country=? AND quad=? AND bucket>=? AND bucket<=?",
        (iso3, quad, hours[0], hours[-1]))}
    out = []
    for h in hours:
        r = by.get(h)
        out.append({"bucket": h, "n_articles": r["n_urls"] if r else 0, "n_events": r["n_events"] if r else 0,
                    "mean_tone": round(r["tone_sum"] / r["n_events"], 2) if r and r["n_events"] else None})
    return out


def _indicators(c, countries: list[str]) -> list[dict]:
    out = []
    for iso in countries:
        seen = set()
        for r in c.execute("SELECT * FROM indicators WHERE country=? ORDER BY code, period DESC", (iso,)):
            if r["code"] in seen:
                continue
            seen.add(r["code"])
            out.append({"country": iso, "code": r["code"], "name": r["name"], "period": r["period"],
                        "value": r["value"], "unit": r["unit"],
                        "source_name": SOURCE_BY_KEY.get(r["source_key"], {}).get("name", r["source_key"]),
                        "data_label": SOURCE_BY_KEY.get(r["source_key"], {}).get("label")})
    return out


@router.get("/events/{event_id}")
def get_event(request: Request, event_id: Annotated[int, Path(ge=1, le=2**31 - 1)]):
    ctx = Ctx()
    c = ctx.c
    c.execute("BEGIN")  # one read snapshot for the event and its documents
    try:
        out, r, doc_rows = _read_event(ctx, event_id)
    finally:
        c.execute("COMMIT")
    out["model_summary"] = _model_summary(request, ctx, r, doc_rows)
    return out


def _read_event(ctx: Ctx, event_id: int):
    c = ctx.c
    r = c.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
    if not r:
        raise ApiError(404, "not_found", f"event {event_id} not found")
    out = event_summary(r, ctx)
    syn = json.loads(r["synthesis_json"]) if r["synthesis_json"] else {"method": "computed-template", "sentences": []}
    doc_rows = c.execute(
        "SELECT d.* FROM event_docs e JOIN documents d ON d.id=e.doc_id WHERE e.event_id=? ORDER BY e.rank", (event_id,)).fetchall()
    docs = [doc_object(d, ctx, n=i + 1) for i, d in enumerate(doc_rows)]
    series: list[dict] = []
    if r["kind"] == "anomaly":
        _, iso3, quad, bucket = r["key"].split(":", 3)
        hours = [h for h in complete_hours(c) if h <= bucket][-48:]
        series = _series(c, iso3, int(quad), hours)
        for s in series:
            s["is_current"] = s["bucket"] == bucket
    countries = json.loads(r["countries_json"])
    ind_countries = countries[:3]
    if not ind_countries and any(d["source_key"] == "ecb_press" for d in docs):
        ind_countries = ["EMU"]
    age = max((ctx.now - parse_iso_z(r["last_seen"])).total_seconds() / 3600.0, 0.0)
    _, parts = anomaly.score_event(r["volume_z"], r["tone_z"], r["n_domains"], age)
    out.update({
        "synthesis": syn, "model_summary": None,
        "documents": docs, "series": series, "indicators": _indicators(c, ind_countries),
        "score_parts": {k: round(v, 3) + 0.0 for k, v in parts.items()},
    })
    return out, r, doc_rows


def _model_summary(request: Request, ctx: Ctx, ev, doc_rows) -> dict | None:
    cfg = config.get()
    if not (ctx.settings.get("model_summary") and cfg.anthropic_api_key and doc_rows):
        return None
    # Cache key: the sorted cited document ids (stored in the `event_updated_at` column), not updated_at.
    cache_key = "docs:" + ",".join(str(i) for i in sorted(d["id"] for d in doc_rows))
    cached = ctx.c.execute("SELECT * FROM model_summaries WHERE event_id=?", (ev["id"],)).fetchone()
    if cached and cached["event_updated_at"] == cache_key and cached["model"] == cfg.anthropic_model:
        return json.loads(cached["summary_json"])
    sched = getattr(request.app.state, "scheduler", None)
    if sched is None:
        return None
    docs = [{"title": d["title"], "domain": d["domain"], "summary": d["summary"], "published_at": d["published_at"]}
            for d in doc_rows]
    try:
        result = llm.generate(sched.http, cfg.anthropic_api_key, cfg.anthropic_model, ev["title"], docs)
    except Exception:
        return None
    if result:
        with db.write_tx() as w:
            w.execute("INSERT OR REPLACE INTO model_summaries(event_id,event_updated_at,model,summary_json,created_at) "
                      "VALUES (?,?,?,?,?)", (ev["id"], cache_key, cfg.anthropic_model, json.dumps(result), iso_z(utcnow())))
    return result


# ------------------------------------------------------------------ documents

@router.get("/documents")
def list_documents(
    q: str | None = Query(None, max_length=200), source: str | None = None, country: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
):
    ctx = Ctx()
    where, args = [], []
    if q:
        where.append("title LIKE ? ESCAPE '\\'"); args.append(_like(q))
    if source:
        where.append("source_key=?"); args.append(source)
    if country:
        where.append("EXISTS (SELECT 1 FROM json_each(documents.countries_json) WHERE value=?)"); args.append(country.upper())
    w = (" WHERE " + " AND ".join(where)) if where else ""
    total = ctx.c.execute(f"SELECT COUNT(*) AS n FROM documents{w}", args).fetchone()["n"]
    rows = ctx.c.execute(f"SELECT * FROM documents{w} ORDER BY published_at DESC, id DESC LIMIT ? OFFSET ?",
                         args + [limit, offset]).fetchall()
    return {"total": total, "items": [doc_object(r, ctx) for r in rows]}


# ------------------------------------------------------------------ countries

@router.get("/countries")
def list_countries():
    c = db.conn()
    agg: dict[str, dict] = {}
    for r in c.execute("SELECT countries_json, score, volume_z FROM events"):
        for iso in json.loads(r["countries_json"]):
            a = agg.setdefault(iso, {"n_events": 0, "max_score": 0.0, "max_volume_z": None})
            a["n_events"] += 1
            a["max_score"] = max(a["max_score"], r["score"])
            if r["volume_z"] is not None:
                a["max_volume_z"] = r["volume_z"] if a["max_volume_z"] is None else max(a["max_volume_z"], r["volume_z"])
    items = [{"iso3": iso, "iso_num": iso_numeric(iso), "name": country_name(iso), "n_events": a["n_events"],
              "max_score": round(a["max_score"], 1),
              "max_volume_z": None if a["max_volume_z"] is None else round(a["max_volume_z"], 2)}
             for iso, a in agg.items() if iso in ISO3_INFO]
    items.sort(key=lambda x: (-x["max_score"], x["iso3"]))
    return {"items": items}


@router.get("/countries/{iso3}")
def get_country(iso3: str):
    iso3 = iso3.upper()
    if iso3 not in ISO3_INFO and iso3 != "EMU":
        raise ApiError(404, "not_found", f"unknown country code {iso3}")
    ctx = Ctx()
    c = ctx.c
    hours = complete_hours(c)[-72:]
    rows = c.execute(
        "SELECT * FROM events WHERE EXISTS (SELECT 1 FROM json_each(events.countries_json) WHERE value=?) "
        "ORDER BY score DESC, id DESC LIMIT 50", (iso3,)).fetchall()
    return {
        "iso3": iso3, "name": country_name(iso3),
        "indicators": _indicators(c, [iso3]),
        "series": {str(q): _series(c, iso3, q, hours) for q in (1, 2, 3, 4)},
        "events": [event_summary(r, ctx) for r in rows],
    }


# -------------------------------------------------------------------- sources

@router.get("/sources")
def list_sources():
    c = db.conn()
    ctx = Ctx()
    cfg = config.get()
    enabled = set(ctx.settings["enabled_sources"])
    items = []
    for s in SOURCES:
        key = s["key"]
        env_vals = {"FRED_API_KEY": cfg.fred_api_key, "ACLED_EMAIL": cfg.acled_email, "ACLED_TOKEN": cfg.acled_token,
                    "RELIEFWEB_APPNAME": cfg.reliefweb_appname}
        key_present = bool(s["needs_key"]) and all(env_vals.get(e) for e in s.get("env", []))
        last = c.execute("SELECT * FROM fetch_log WHERE source_key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        last_ok = c.execute("SELECT finished_at, items FROM fetch_log WHERE source_key=? AND ok=1 ORDER BY id DESC LIMIT 1",
                            (key,)).fetchone()
        if s["needs_key"]:
            status, is_enabled = "needs_key", False
        elif key not in enabled:
            status, is_enabled = "disabled", False
        elif not last:
            status, is_enabled = "never_run", True
        else:
            is_enabled = True
            recent_ok = (key == "gdelt" and last_ok
                         and ctx.now - parse_iso_z(last_ok["finished_at"]) <= timedelta(minutes=60))
            status = "ok" if (last["ok"] or recent_ok) else "error"
        items.append({
            "key": key, "name": s["name"], "kind": s["kind"], "licence": s["licence"], "enabled": is_enabled,
            "needs_key": s["needs_key"], "key_present": key_present,
            "key_env": s.get("key_env"), "unlocks": s.get("unlocks"), "status": status,
            "last_fetch": last_ok["finished_at"] if last_ok else None,
            "last_items": last_ok["items"] if last_ok else None,
            "last_error": last["error"] if status == "error" and last else None,
            "data_label": ctx.label(key) if last_ok else None,
            "homepage": s["homepage"],
        })
    return {"items": items}


# --------------------------------------------------------------------- ingest

@router.get("/ingest/status")
def ingest_status():
    return STATE.snapshot()


@router.post("/ingest", status_code=202)
def trigger_ingest(request: Request):
    sched = getattr(request.app.state, "scheduler", None)
    if sched is None:
        raise ApiError(503, "scheduler_disabled", "the background scheduler is disabled (GI_DISABLE_SCHEDULER)")
    ok, reason = sched.request_run()
    if not ok:
        raise ApiError(429, "rate_limited", reason or "too many requests")
    return {"started": True}


# ------------------------------------------------------------------- settings

class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_minutes: Annotated[int, Field(strict=True, ge=5, le=240)] | None = None
    backfill_hours: Annotated[int, Field(strict=True, ge=24, le=168)] | None = None
    z_threshold: Annotated[float, Field(strict=True, ge=2, le=10)] | None = None
    cluster_threshold: Annotated[float, Field(strict=True, ge=0.1, le=0.9)] | None = None
    enabled_sources: list[str] | None = None
    model_summary: Annotated[bool, Field(strict=True)] | None = None

    @field_validator("enabled_sources")
    @classmethod
    def _sources(cls, v):
        if v is None:
            return v
        if len(set(v)) != len(v):
            raise ValueError("enabled_sources contains duplicates")
        for k in v:
            if k not in SOURCE_BY_KEY:
                raise ValueError(f"unknown source '{k}'")
            if k not in IMPLEMENTED:
                raise ValueError(f"source '{k}' needs an API key and is not implemented in this build")
        return v


def _settings_out() -> dict:
    s = db.get_settings()
    s["model_key_present"] = bool(config.get().anthropic_api_key)
    return s


@router.get("/settings")
def get_settings():
    return _settings_out()


@router.put("/settings")
def put_settings(body: SettingsIn, request: Request):
    values = body.model_dump(exclude_none=True)
    if values:
        db.put_settings(values)
    sched = getattr(request.app.state, "scheduler", None)
    if "refresh_minutes" in values and sched is not None:
        sched.reschedule()  # recompute the current wait and next_run
    return _settings_out()
