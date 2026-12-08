"""ingest -> dedup -> cluster -> score -> synthesise. All database work lives here.

The detection modules under app/detect are pure; this module reads rows, calls
them, and writes the results back.
"""
from __future__ import annotations

import json
import logging
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from . import config, db
from .detect import anomaly, cluster, dedup, synth
from .detect.countries import ISO3_INFO, country_name
from .detect.text import canonical_url, domain_of, iso_z, meaningful_title, parse_iso_z, slug_to_title
from .http import FetchError, HttpClient
from .sources import SOURCE_BY_KEY, SOURCE_TOPIC, RawDoc
from .sources import ecb, gdacs, gdelt, rss, treasury, usgs, who, worldbank

log = logging.getLogger("gi.pipeline")

GDELT_DOC_HOURS = 24          # documents/hits stored only for slots this recent
GDELT_DOC_KEEP_HOURS = 36     # unreferenced GDELT documents older than this are pruned
CLUSTER_GDELT_CAP = 3000      # GDELT documents entering dedup/clustering (most mentioned first)
CLUSTER_LOOKBACK_HOURS = 72
EVENT_RETENTION_DAYS = 14
INDICATOR_REFRESH_HOURS = 24
BACKFILL_WORKERS = 4
ANOMALY_DOC_LIMIT = 12
MAX_SLOT_ATTEMPTS = 3


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def complete_hours(c) -> list[str]:
    """Hour buckets whose four 15-minute slots were all fetched, oldest first."""
    rows = c.execute(
        "SELECT substr(slot,1,4)||'-'||substr(slot,5,2)||'-'||substr(slot,7,2)||'T'||substr(slot,9,2) AS b, "
        "COUNT(*) AS n FROM gdelt_slots WHERE status='ok' GROUP BY b HAVING n=4 ORDER BY b")
    return [r["b"] for r in rows]


# --------------------------------------------------------------- ingest state

class IngestState:
    def __init__(self):
        self._lock = threading.Lock()
        self._s = {"running": False, "phase": "idle", "progress": 0.0, "message": "",
                   "last_run": None, "next_run": None, "last_ok": None, "last_error": None}

    def update(self, **kw) -> None:
        with self._lock:
            self._s.update(kw)

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self._s)


STATE = IngestState()


# ------------------------------------------------------------------- storage

def _doc_params(d: RawDoc, now: datetime) -> tuple:
    return (d.source_key, d.url, canonical_url(d.url), domain_of(d.url), d.title[:500],
            1 if d.title_derived else 0, d.summary or None, iso_z(d.published_at), iso_z(now),
            json.dumps(d.countries), d.lat, d.lon, d.tone)


def store_docs(docs: list[RawDoc], now: datetime) -> dict[str, int]:
    """Upsert documents by canonical URL. Returns {canon_url: id}."""
    ids: dict[str, int] = {}
    with db.write_tx() as c:
        for d in docs:
            p = _doc_params(d, now)
            c.execute(
                "INSERT INTO documents(source_key,url,canon_url,domain,title,title_derived,summary,"
                "published_at,fetched_at,countries_json,lat,lon,tone) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(canon_url) DO UPDATE SET title=excluded.title, summary=excluded.summary, "
                "fetched_at=excluded.fetched_at, countries_json=excluded.countries_json, "
                "lat=COALESCE(excluded.lat, lat), lon=COALESCE(excluded.lon, lon)",
                p,
            )
            row = c.execute("SELECT id FROM documents WHERE canon_url=?", (p[2],)).fetchone()
            ids[p[2]] = row["id"]
    return ids


def _age_hours(last_seen: str, now: datetime) -> float:
    return max((now - parse_iso_z(last_seen)).total_seconds() / 3600.0, 0.0)


def upsert_event(c, spec: dict, now: datetime) -> int:
    """Insert or update an event by key, relink its documents, recompute counts, score, synthesis.

    spec: key, kind, title, countries, topic, first_seen, last_seen, doc_ids (ordered),
          volume_z, tone_z, observed, baseline_median, baseline_n, extra (synthesis inputs).
    """
    doc_ids: list[int] = spec["doc_ids"]
    ph = ",".join("?" * len(doc_ids))
    rows = {r["id"]: r for r in c.execute(
        f"SELECT id,title,domain,summary,published_at,title_derived FROM documents WHERE id IN ({ph})", doc_ids)}
    ordered = [rows[i] for i in doc_ids if i in rows]
    docs_for_synth = [{"title": r["title"], "domain": r["domain"], "summary": r["summary"],
                       "published_at": r["published_at"], "title_derived": bool(r["title_derived"])}
                      for r in ordered]
    # anomalies: the hour's distinct domains (GDELT aggregate), not the stored sample's
    n_domains = spec.get("n_domains") or len({r["domain"] for r in ordered})
    sentences = synth.synthesize({"kind": spec["kind"], **spec.get("extra", {})}, docs_for_synth)
    vz, tz = spec.get("volume_z"), spec.get("tone_z")
    score, _ = anomaly.score_event(vz, tz, n_domains, _age_hours(spec["last_seen"], now))
    existing = c.execute("SELECT id, first_seen FROM events WHERE key=?", (spec["key"],)).fetchone()
    first_seen = min(existing["first_seen"], spec["first_seen"]) if existing else spec["first_seen"]
    vals = (spec["kind"], spec["title"][:300], json.dumps(spec["countries"]), spec["topic"], first_seen,
            spec["last_seen"], score, vz, tz, spec.get("observed"), spec.get("baseline_median"),
            spec.get("baseline_n"), len(ordered), n_domains,
            json.dumps({"method": synth.METHOD, "sentences": sentences}), synth.METHOD, iso_z(now))
    if existing:
        event_id = existing["id"]
        c.execute(
            "UPDATE events SET kind=?,title=?,countries_json=?,topic=?,first_seen=?,last_seen=?,score=?,"
            "volume_z=?,tone_z=?,observed=?,baseline_median=?,baseline_n=?,n_docs=?,n_domains=?,"
            "synthesis_json=?,synthesis_method=?,updated_at=? WHERE id=?", vals + (event_id,))
    else:
        cur = c.execute(
            "INSERT INTO events(kind,title,countries_json,topic,first_seen,last_seen,score,volume_z,tone_z,"
            "observed,baseline_median,baseline_n,n_docs,n_domains,synthesis_json,synthesis_method,updated_at,key) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", vals + (spec["key"],))
        event_id = cur.lastrowid
    c.execute("DELETE FROM event_docs WHERE event_id=?", (event_id,))
    c.executemany("INSERT INTO event_docs(event_id,doc_id,rank) VALUES (?,?,?)",
                  [(event_id, r["id"], i) for i, r in enumerate(ordered)])
    return event_id


# ----------------------------------------------------------------- the pipeline

class Pipeline:
    def __init__(self, http: HttpClient, stop: threading.Event):
        self.http = http
        self.stop = stop
        self._run_lock = threading.Lock()
        self._missing: set[str] = set()   # old slots that returned 404 (retried after a restart)
        self.unknown_fips: Counter = Counter(db.get_internal("_unknown_fips", {}) or {})

    # ------------------------------------------------------------- entry point
    def run_cycle(self, trigger: str = "schedule") -> bool:
        """One full refresh. Returns False if a cycle was already running."""
        if not self._run_lock.acquire(blocking=False):
            return False
        try:
            STATE.update(running=True, phase="starting", progress=0.0, message=f"refresh ({trigger})")
            settings = db.get_settings()
            enabled = set(settings["enabled_sources"])
            now = utcnow()
            failures: list[str] = []

            def stage(name: str, fn) -> None:
                """Each stage has its own try so one failure never blocks the others (or detect)."""
                try:
                    fn()
                except Exception as exc:  # noqa: BLE001
                    log.exception("stage %s failed", name)
                    failures.append(f"{name}: {type(exc).__name__}: {exc}"[:150])

            stage("gdelt-newest", lambda: self._gdelt_newest(enabled, now))
            stage("feeds", lambda: self._feeds(enabled, now))
            stage("indicators", lambda: self._indicators(enabled))
            stage("backfill", lambda: self._gdelt_backfill(enabled, settings["backfill_hours"]))
            STATE.update(phase="detect", progress=0.97, message="detecting events")
            stage("detect", lambda: self.detect(utcnow()))
            ok, err = (not failures), ("; ".join(failures)[:400] or None)
            STATE.update(running=False, phase="idle", progress=1.0, last_run=iso_z(utcnow()),
                         message="", last_ok=ok, last_error=err)
            return True
        finally:
            self._run_lock.release()

    # ------------------------------------------------------------------ GDELT
    def _done_slots(self) -> set[str]:
        return {r["slot"] for r in db.conn().execute("SELECT slot FROM gdelt_slots WHERE status='ok'")}

    def _given_up_slots(self) -> set[str]:
        """Slots that failed to parse MAX_SLOT_ATTEMPTS times; not retried (their hour stays incomplete)."""
        return {r["slot"] for r in db.conn().execute(
            "SELECT slot FROM gdelt_slots WHERE status='failed' AND rows>=?", (MAX_SLOT_ATTEMPTS,))}

    def _record_slot_failure(self, slot: str, now: datetime, reason: str) -> None:
        log.warning("gdelt slot %s failed: %s", slot, reason)
        with db.write_tx() as c:
            row = c.execute("SELECT rows FROM gdelt_slots WHERE slot=? AND status='failed'", (slot,)).fetchone()
            attempts = (row["rows"] if row and row["rows"] else 0) + 1
            c.execute("INSERT OR REPLACE INTO gdelt_slots(slot,status,rows,fetched_at) VALUES (?,?,?,?)",
                      (slot, "failed", attempts, iso_z(now)))

    def _slot_todo(self, hours: int, now: datetime) -> list[str]:
        slots = gdelt.candidate_slots(now, hours)
        try:
            ptr = gdelt.fetch_pointer(self.http)
        except FetchError as exc:
            log.warning("gdelt pointer failed: %s", exc)
            ptr = None
        if ptr and ptr not in slots and ptr > slots[0]:
            slots.insert(0, ptr)
        done = self._done_slots() | self._given_up_slots()
        return [s for s in slots if s not in done and s not in self._missing]

    def process_slot(self, slot: str, now: datetime) -> str:
        """Fetch, parse and store one slot. Returns 'ok', 'missing' or 'error'."""
        try:
            status, value = gdelt.fetch_slot(self.http, slot)
        except FetchError as exc:
            if str(exc).startswith(("parse error", "response too large")):
                self._record_slot_failure(slot, now, str(exc))
            else:
                log.warning("gdelt slot %s failed: %s", slot, exc)
            return "error"
        if status == 404:
            if (now - gdelt.parse_slot(slot)) > timedelta(hours=2):
                self._missing.add(slot)
            return "missing"
        if status != 200 or value is None:
            return "error"
        rows, stats = value
        if stats.get("skipped_bad_url"):
            log.warning("gdelt %s: skipped %d row(s) with malformed URLs", slot, stats["skipped_bad_url"])
        if not rows:
            self._record_slot_failure(slot, now, f"no valid rows ({stats.get('rows_total', 0)} parsed)")
            return "error"
        aggs, groups, docs = gdelt.aggregate(rows)
        bucket = gdelt.bucket_of(slot)
        slot_dt = gdelt.parse_slot(slot)
        keep_docs = (now - slot_dt) <= timedelta(hours=GDELT_DOC_HOURS)
        with db.write_tx() as c:
            if c.execute("SELECT 1 FROM gdelt_slots WHERE slot=? AND status='ok'", (slot,)).fetchone():
                return "ok"
            for (iso3, quad), a in aggs.items():
                c.execute(
                    "INSERT INTO gdelt_agg(bucket,country,quad,n_events,n_mentions,n_urls,tone_sum,goldstein_sum) "
                    "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(bucket,country,quad) DO UPDATE SET "
                    "n_events=n_events+excluded.n_events, n_mentions=n_mentions+excluded.n_mentions, "
                    "n_urls=n_urls+excluded.n_urls, tone_sum=tone_sum+excluded.tone_sum, "
                    "goldstein_sum=goldstein_sum+excluded.goldstein_sum",
                    (bucket, iso3, quad, a["n_events"], a["n_mentions"], a["n_urls"], a["tone_sum"], a["goldstein_sum"]))
            if keep_docs:
                url_ids: dict[str, int] = {}
                wanted = {u for top in groups.values() for u, _ in top}
                for url in wanted:
                    info = docs[url]
                    title, derived = slug_to_title(url)
                    canon = canonical_url(url)
                    c.execute(
                        "INSERT OR IGNORE INTO documents(source_key,url,canon_url,domain,title,title_derived,summary,"
                        "published_at,fetched_at,countries_json,lat,lon,tone) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("gdelt", url, canon, domain_of(url), title[:500], 1 if derived else 0, None,
                         iso_z(slot_dt), iso_z(now), json.dumps(info["countries"]), info["lat"], info["lon"], info["tone"]))
                    url_ids[url] = c.execute("SELECT id FROM documents WHERE canon_url=?", (canon,)).fetchone()["id"]
                for (iso3, quad), doms in gdelt.group_domains(rows).items():
                    c.executemany("INSERT OR IGNORE INTO gdelt_hour_domains(bucket,country,quad,domain) VALUES (?,?,?,?)",
                                  [(bucket, iso3, quad, d) for d in doms])
                for (iso3, quad), top in groups.items():
                    for url, mentions in top:
                        c.execute(
                            "INSERT INTO gdelt_doc_hits(doc_id,bucket,country,quad,n_mentions) VALUES (?,?,?,?,?) "
                            "ON CONFLICT(doc_id,bucket,country,quad) DO UPDATE SET n_mentions=n_mentions+excluded.n_mentions",
                            (url_ids[url], bucket, iso3, quad, mentions))
            c.execute("INSERT OR REPLACE INTO gdelt_slots(slot,status,rows,fetched_at) VALUES (?,?,?,?)",
                      (slot, "ok", len(rows), iso_z(now)))
        if stats.get("unknown_fips"):
            self.unknown_fips.update(stats["unknown_fips"])
            db.put_internal("_unknown_fips", dict(self.unknown_fips))
        return "ok"

    def _gdelt_newest(self, enabled: set[str], now: datetime) -> None:
        if "gdelt" not in enabled:
            return
        STATE.update(phase="gdelt-latest", progress=0.02, message="fetching newest GDELT slot")
        todo = self._slot_todo(db.get_settings()["backfill_hours"], now)
        for slot in todo[:6]:  # newest first; 404 means not published yet, so try the next older
            if self.stop.is_set():
                return
            if self.process_slot(slot, now) == "ok":
                break
        STATE.update(progress=0.05)

    def _gdelt_backfill(self, enabled: set[str], hours: int) -> None:
        if "gdelt" not in enabled:
            return
        now = utcnow()
        todo = self._slot_todo(hours, now)
        total = len(todo)
        if total == 0:
            return
        done = 0
        ok = 0
        STATE.update(phase="backfill", progress=0.15, message=f"GDELT backfill 0/{total} slots")
        with ThreadPoolExecutor(max_workers=BACKFILL_WORKERS, thread_name_prefix="gdelt") as pool:
            futures = [pool.submit(self._backfill_one, s, now) for s in todo]
            try:
                for fut in as_completed(futures):
                    done += 1
                    if fut.result() == "ok":
                        ok += 1
                    STATE.update(progress=0.15 + 0.80 * done / total,
                                 message=f"GDELT backfill {done}/{total} slots ({ok} stored)")
                    if self.stop.is_set():
                        for f in futures:
                            f.cancel()
                        break
            finally:
                for f in futures:
                    f.cancel()

    def _backfill_one(self, slot: str, now: datetime) -> str:
        if self.stop.is_set():
            return "cancelled"
        return self.process_slot(slot, now)

    # ------------------------------------------------------------ feeds/alerts
    def _feeds(self, enabled: set[str], now: datetime) -> None:
        STATE.update(phase="feeds", progress=0.08, message="fetching feeds and alerts")
        jobs = [(k, lambda k=k: rss.fetch_feed(self.http, k)) for k in rss.FEED_BY_KEY]
        jobs += [("usgs", lambda: usgs.fetch(self.http)), ("gdacs", lambda: gdacs.fetch(self.http)),
                 ("who", lambda: who.fetch(self.http))]
        for key, job in jobs:
            if key not in enabled or self.stop.is_set():
                continue
            try:
                docs = job()
                self._ingest_docs(key, docs, now)
            except FetchError as exc:
                log.warning("source %s failed: %s", key, exc)
                continue
            except Exception:
                log.exception("source %s crashed", key)
                continue

    def _ingest_docs(self, key: str, docs: list[RawDoc], now: datetime) -> None:
        if not docs:
            return
        ids = store_docs(docs, now)
        src_name = SOURCE_BY_KEY[key]["name"]
        with db.write_tx() as c:
            for d in docs:
                if not d.alert:
                    continue
                doc_id = ids[canonical_url(d.url)]
                first = d.alert.get("first_seen", d.published_at)
                last = d.alert.get("last_seen", d.published_at)
                if now - last > timedelta(days=EVENT_RETENTION_DAYS):
                    continue  # too old to show; the document is still stored
                upsert_event(c, {
                    "key": f"alert:{key}:{d.alert['ext_id']}", "kind": "alert", "title": d.title,
                    "countries": d.countries, "topic": d.alert["topic"], "first_seen": iso_z(first), "last_seen": iso_z(last),
                    "doc_ids": [doc_id],
                    "extra": {"source_name": src_name, "facts": d.alert["facts"]},
                }, now)

    # -------------------------------------------------------------- indicators
    def _indicators_due(self, key: str, now: datetime) -> bool:
        row = db.conn().execute(
            "SELECT MAX(finished_at) AS t FROM fetch_log WHERE source_key=? AND ok=1", (key,)).fetchone()
        if not row["t"]:
            return True
        return now - parse_iso_z(row["t"]) >= timedelta(hours=INDICATOR_REFRESH_HOURS)

    def _indicators(self, enabled: set[str]) -> None:
        STATE.update(phase="indicators", progress=0.12, message="refreshing indicators")
        now = utcnow()
        for key, mod in (("worldbank", worldbank), ("ecb_fx", ecb), ("treasury", treasury)):
            if key not in enabled or self.stop.is_set() or not self._indicators_due(key, now):
                continue
            try:
                rows = mod.fetch(self.http)
            except FetchError as exc:
                log.warning("indicator source %s failed: %s", key, exc)
                continue
            except Exception:
                log.exception("indicator source %s crashed", key)
                continue
            with db.write_tx() as c:
                c.executemany(
                    "INSERT INTO indicators(country,code,name,period,value,unit,source_key,fetched_at) "
                    "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(country,code,period) DO UPDATE SET "
                    "value=excluded.value, name=excluded.name, unit=excluded.unit, fetched_at=excluded.fetched_at",
                    [(r["country"], r["code"], r["name"], r["period"], r["value"], r["unit"], r["source_key"], iso_z(now))
                     for r in rows])

    # --------------------------------------------------------------- detection
    def detect(self, now: datetime) -> dict:
        """dedup -> cluster -> anomalies -> rescore -> prune. Safe to run at any time."""
        settings = db.get_settings()
        cfg = config.get()
        c = db.conn()
        cutoff = iso_z(now - timedelta(hours=CLUSTER_LOOKBACK_HOURS))
        cand = self._candidate_docs(c, cutoff)
        self._dedup(cand)
        self._clusters(c, cand, settings["cluster_threshold"], now)
        diag = self._anomalies(c, settings["z_threshold"], cfg.min_baseline_hours, cfg.min_articles, cfg.min_domains, now)
        self._rescore(c, now)
        self._prune(c, now)
        return diag

    @staticmethod
    def _candidate_docs(c, cutoff: str) -> list[dict]:
        rows = list(c.execute(
            "SELECT id,source_key,title,summary,domain,published_at,title_derived,countries_json,dup_of "
            "FROM documents WHERE source_key!='gdelt' AND published_at>=?", (cutoff,)))
        rows += list(c.execute(
            "SELECT d.id,d.source_key,d.title,d.summary,d.domain,d.published_at,d.title_derived,d.countries_json,d.dup_of "
            "FROM documents d JOIN gdelt_doc_hits h ON h.doc_id=d.id WHERE d.source_key='gdelt' AND d.published_at>=? "
            "GROUP BY d.id ORDER BY SUM(h.n_mentions) DESC LIMIT ?", (cutoff, CLUSTER_GDELT_CAP)))
        out = []
        for r in rows:
            # Derived titles that are just a domain, or too short to carry meaning, would form junk
            # clusters; the documents stay stored (anomaly events may cite them) but are not clustered.
            if r["title_derived"] and not meaningful_title(r["title"], r["domain"]):
                continue
            out.append({"id": r["id"], "source_key": r["source_key"], "title": r["title"], "summary": r["summary"] or "",
                        "domain": r["domain"], "ts": parse_iso_z(r["published_at"]).timestamp(),
                        "title_derived": bool(r["title_derived"]), "countries": json.loads(r["countries_json"]),
                        "dup_of": r["dup_of"], "published_at": r["published_at"]})
        return out

    @staticmethod
    def _dedup(cand: list[dict]) -> None:
        roots = [d for d in cand if d["dup_of"] is None]
        found = dedup.find_near_duplicates(roots)
        if not found:
            return
        by_id = {d["id"]: d for d in cand}
        with db.write_tx() as c:
            c.executemany("UPDATE documents SET dup_of=? WHERE id=? AND dup_of IS NULL",
                          [(earlier, later) for later, earlier in found.items()])
        for later, earlier in found.items():
            by_id[later]["dup_of"] = earlier

    def _clusters(self, c, cand: list[dict], threshold: float, now: datetime) -> None:
        docs = [d for d in cand if d["dup_of"] is None]
        result = cluster.cluster_documents(docs, threshold=threshold, window_hours=CLUSTER_LOOKBACK_HOURS)
        by_id = {d["id"]: d for d in docs}
        keys = set()
        with db.write_tx() as w:
            for cl in result:
                members = [by_id[i] for i in cl["doc_ids"]]
                key = f"cluster:{min(cl['doc_ids'])}"
                keys.add(key)
                cc = Counter(iso for m in members for iso in m["countries"])
                countries = [iso for iso, _ in sorted(cc.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
                topics = Counter(SOURCE_TOPIC.get(m["source_key"], "general") for m in members
                                 if SOURCE_TOPIC.get(m["source_key"], "general") != "general")
                topic = topics.most_common(1)[0][0] if topics else "general"
                first = iso_z(datetime.fromtimestamp(cl["first_ts"], timezone.utc))
                last = iso_z(datetime.fromtimestamp(cl["last_ts"], timezone.utc))
                title = by_id[cl["representative_id"]]["title"]
                upsert_event(w, {"key": key, "kind": "cluster", "title": title, "countries": countries,
                                 "topic": topic, "first_seen": first, "last_seen": last,
                                 "doc_ids": cl["doc_ids"], "extra": {}}, now)
            stale = [r["id"] for r in w.execute("SELECT id,key FROM events WHERE kind='cluster'") if r["key"] not in keys]
            for eid in stale:
                w.execute("DELETE FROM event_docs WHERE event_id=?", (eid,))
                w.execute("DELETE FROM events WHERE id=?", (eid,))

    def _anomalies(self, c, z_threshold: float, min_baseline: int, min_articles: int, min_domains: int,
                   now: datetime) -> dict:
        hours = complete_hours(c)
        diag = {"evaluated_at": iso_z(now), "bucket": None, "baseline_hours": max(len(hours) - 1, 0),
                "series_evaluated": 0, "series_with_min_articles": 0, "series_with_min_domains": 0, "anomalies": 0,
                "max_volume_z": None, "max_volume_z_series": None, "max_volume_z_domains": None,
                "max_volume_z_observed": None,
                "min_tone_z": None, "min_tone_z_series": None, "skipped_no_docs": 0, "note": None}
        if not hours:
            diag["note"] = "no complete GDELT hour yet"
            db.put_internal("_detection", diag)
            return diag
        target = hours[-1]
        baseline_hours = hours[:-1]
        diag["bucket"] = target
        if len(baseline_hours) < min_baseline:
            diag["note"] = f"baseline has {len(baseline_hours)} complete hours; {min_baseline} needed"
            db.put_internal("_detection", diag)
            return diag
        base_set = set(baseline_hours)
        series: dict[tuple, dict] = defaultdict(dict)
        for r in c.execute("SELECT bucket,country,quad,n_events,n_urls,tone_sum FROM gdelt_agg WHERE bucket>=? AND bucket<=?",
                           (baseline_hours[0], target)):
            if r["bucket"] == target or r["bucket"] in base_set:
                series[(r["country"], r["quad"])][r["bucket"]] = (r["n_urls"], r["tone_sum"], r["n_events"])
        domain_counts = {(r["country"], r["quad"]): r["n"] for r in c.execute(
            "SELECT country,quad,COUNT(*) AS n FROM gdelt_hour_domains WHERE bucket=? GROUP BY country,quad", (target,))}
        target_start = datetime.strptime(target, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
        specs = []
        for (iso3, quad), by_bucket in series.items():
            if target not in by_bucket:
                continue
            n_obs, tone_sum, n_ev = by_bucket[target]
            counts = [by_bucket.get(h, (0, 0.0, 0))[0] for h in baseline_hours]
            tones = [by_bucket[h][1] / by_bucket[h][2] for h in baseline_hours if h in by_bucket and by_bucket[h][2] > 0]
            mean_tone = tone_sum / n_ev if n_ev else None
            n_dom = domain_counts.get((iso3, quad), 0)
            ev = anomaly.evaluate_series(n_obs, mean_tone, counts, tones, z_threshold, min_baseline, min_articles,
                                         n_dom, min_domains)
            ev["n_events"] = n_ev
            diag["series_evaluated"] += 1
            if n_obs >= min_articles and ev["volume_z"] is not None:
                diag["series_with_min_articles"] += 1
                if n_dom >= min_domains:
                    diag["series_with_min_domains"] += 1
                if diag["max_volume_z"] is None or ev["volume_z"] > diag["max_volume_z"]:
                    diag["max_volume_z"], diag["max_volume_z_series"] = round(ev["volume_z"], 2), f"{iso3}/q{quad}"
                    diag["max_volume_z_domains"], diag["max_volume_z_observed"] = n_dom, n_obs
                if ev["tone_z"] is not None and (diag["min_tone_z"] is None or ev["tone_z"] < diag["min_tone_z"]):
                    diag["min_tone_z"], diag["min_tone_z_series"] = round(ev["tone_z"], 2), f"{iso3}/q{quad}"
            if ev["is_anomaly"]:
                specs.append((iso3, quad, ev, mean_tone))
        with db.write_tx() as w:
            for iso3, quad, ev, mean_tone in specs:
                hits = [r["doc_id"] for r in w.execute(
                    "SELECT doc_id FROM gdelt_doc_hits WHERE bucket=? AND country=? AND quad=? "
                    "ORDER BY n_mentions DESC, doc_id LIMIT ?", (target, iso3, quad, ANOMALY_DOC_LIMIT))]
                if not hits:
                    diag["skipped_no_docs"] += 1
                    continue
                name = country_name(iso3)
                kind_word = "coverage spike" if ev["reason"] == "volume" else "tone drop"
                upsert_event(w, {
                    "key": f"anomaly:{iso3}:{quad}:{target}", "kind": "anomaly",
                    "title": f"{anomaly.QUAD_LABEL[quad]} {kind_word}: {name}",
                    "countries": [iso3], "topic": anomaly.QUAD_TOPIC[quad],
                    "first_seen": iso_z(target_start), "last_seen": iso_z(target_start + timedelta(hours=1)),
                    "doc_ids": hits, "n_domains": ev["n_domains"], "volume_z": ev["volume_z"], "tone_z": ev["tone_z"],
                    "observed": ev["observed"], "baseline_median": ev["baseline_median"], "baseline_n": ev["baseline_n"],
                    "extra": {"country_name": name, "quad": quad, "bucket": target, "observed": ev["observed"], "n_domains_hour": ev["n_domains"], "n_events": ev["n_events"],
                              "baseline_median": ev["baseline_median"], "baseline_n": ev["baseline_n"],
                              "volume_z": ev["volume_z"], "tone_z": ev["tone_z"], "mean_tone": mean_tone,
                              "tone_median": ev["tone_median"]},
                }, now)
                diag["anomalies"] += 1
        db.put_internal("_detection", diag)
        return diag

    @staticmethod
    def _rescore(c, now: datetime) -> None:
        rows = list(c.execute("SELECT id,last_seen,volume_z,tone_z,n_domains FROM events"))
        with db.write_tx() as w:
            for r in rows:
                score, _ = anomaly.score_event(r["volume_z"], r["tone_z"], r["n_domains"], _age_hours(r["last_seen"], now))
                w.execute("UPDATE events SET score=? WHERE id=?", (score, r["id"]))

    @staticmethod
    def _prune(c, now: datetime) -> None:
        ev_cut = iso_z(now - timedelta(days=EVENT_RETENTION_DAYS))
        gd_cut = iso_z(now - timedelta(hours=GDELT_DOC_KEEP_HOURS))
        doc_cut = iso_z(now - timedelta(days=30))
        agg_cut = (now - timedelta(days=8)).strftime("%Y-%m-%dT%H")
        slot_cut = gdelt.slot_str(now - timedelta(days=8))
        log_cut = iso_z(now - timedelta(days=14))
        with db.write_tx() as w:
            old = [r["id"] for r in w.execute("SELECT id FROM events WHERE last_seen<?", (ev_cut,))]
            for eid in old:
                w.execute("DELETE FROM event_docs WHERE event_id=?", (eid,))
                w.execute("DELETE FROM model_summaries WHERE event_id=?", (eid,))
                w.execute("DELETE FROM events WHERE id=?", (eid,))
            w.execute("DELETE FROM gdelt_doc_hits WHERE doc_id IN (SELECT id FROM documents WHERE source_key='gdelt' "
                      "AND published_at<? AND id NOT IN (SELECT doc_id FROM event_docs))", (gd_cut,))
            w.execute("DELETE FROM documents WHERE source_key='gdelt' AND published_at<? "
                      "AND id NOT IN (SELECT doc_id FROM event_docs)", (gd_cut,))
            w.execute("DELETE FROM documents WHERE source_key!='gdelt' AND published_at<? "
                      "AND id NOT IN (SELECT doc_id FROM event_docs)", (doc_cut,))
            w.execute("DELETE FROM gdelt_agg WHERE bucket<?", (agg_cut,))
            w.execute("DELETE FROM gdelt_hour_domains WHERE bucket<?", (agg_cut,))
            w.execute("DELETE FROM gdelt_slots WHERE slot<?", (slot_cut,))
            w.execute("DELETE FROM fetch_log WHERE finished_at<? AND id NOT IN "
                      "(SELECT MAX(id) FROM fetch_log GROUP BY source_key, ok)", (log_cut,))
