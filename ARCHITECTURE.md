# ARCHITECTURE: Global Intelligence Terminal

Status: this is the build spec. Sections marked "as built" are updated after verification.

## 1. Stack decision (ADR-04-001, 2026-12-08)

| Option | For | Against | Verdict |
|---|---|---|---|
| **FastAPI + SQLite + no-build vanilla JS front end with D3** | Installs on this machine in a 19 MB environment (checked: fastapi 0.165.2, pydantic 2.14.4, uvicorn 0.56.0, httpx 0.29.0 under uv-managed Python 3.13). Typed request validation. One process, one port, one command. SQLite needs no server and no Docker. D3 gives a real projected map without a tile server. | No component framework, so UI state is hand-managed. SQLite is single-writer. | **Chosen** |
| Node (Express) + React/Vite + Postgres | Richer UI tooling | `node_modules` over 150 MB against a 400 MB budget, a build step, Postgres needs Docker (not installed) | Rejected |
| Python standard library only (`http.server`) | Zero dependencies | Hand-written validation and routing, weaker safety | Rejected |
| DuckDB instead of SQLite | Faster analytics | Extra 60 MB wheel; data here is small (thousands of rows per hour, aggregated) | Rejected |

Numerics are plain Python (median, MAD, TF-IDF cosine). Data volumes are a few thousand documents, so numpy and scikit-learn would cost over 100 MB of disk for no measurable benefit. This is a deliberate choice, recorded so it can be revisited if volumes grow.

Dependencies: `fastapi`, `uvicorn`, `httpx`, `defusedxml` (safe XML parsing of untrusted feeds), `pytest` (dev). Front-end libraries are vendored in `web/vendor/` (d3 v7, topojson-client v3, world-atlas `countries-110m.json`) so the app runs offline after first install.

## 2. Layout

```
run.sh                 one-command launcher (env, deps, db init, config check, server)
requirements.txt       direct deps      requirements.lock   pinned, from `uv pip compile`
.env.example           every variable, all optional
app/
  config.py            env parsing and validation, paths, port 8104, host 127.0.0.1
  db.py                SQLite connection, schema, numbered migrations
  http.py              shared httpx client: User-Agent, timeout, host allow-list, retry with backoff
  sources/             one module per source, each: fetch() -> list[RawDoc] or indicator rows
    gdelt.py rss.py usgs.py gdacs.py who.py worldbank.py ecb.py treasury.py
  detect/
    text.py            tokenise, stopwords, URL canonicalisation, slug-to-title
    countries.py       FIPS 10-4 -> ISO3, ISO2 -> ISO3, ISO3 -> name and ISO numeric
    dedup.py           exact and near-duplicate detection
    cluster.py         TF-IDF leader clustering
    anomaly.py         robust z-scores on volume and tone
    synth.py           templated synthesis with per-sentence citations
    llm.py             optional model summary, off without a key
  pipeline.py          ingest -> dedup -> cluster -> score -> synthesise
  scheduler.py         background refresh loop
  api.py               FastAPI routes        main.py   app factory, static files
web/                   index.html, css/, js/ (ES modules), vendor/
tests/                 unit (known-answer fixtures) and integration (recorded payloads)
data/                  SQLite file (git-ignored)
```

## 3. Data model (SQLite)

- `documents(id, source_key, url, canon_url UNIQUE, domain, title, title_derived, summary, published_at, fetched_at, countries_json, lat, lon, tone, dup_of)`
- `gdelt_slots(slot PRIMARY KEY, status, rows, fetched_at)` so a slot is never downloaded twice
- `gdelt_agg(bucket, country, quad, n_events, n_mentions, n_urls, tone_sum, goldstein_sum, PRIMARY KEY(bucket, country, quad))` where `bucket` is the UTC hour `YYYY-MM-DDTHH`
- `gdelt_doc_hits(doc_id, bucket, country, quad, n_mentions)` links articles to the series they contributed to
- `events(id, kind, key UNIQUE, title, countries_json, topic, first_seen, last_seen, score, volume_z, tone_z, observed, baseline_median, baseline_n, n_docs, n_domains, synthesis_json, synthesis_method, updated_at)`
- `event_docs(event_id, doc_id, rank)`
- `indicators(country, code, name, period, value, unit, source_key, fetched_at, PRIMARY KEY(country, code, period))`
- `fetch_log(id, source_key, started_at, finished_at, ok, http_status, items, error)`
- `settings(key PRIMARY KEY, value_json)`, `schema_version(version)`

All times are stored as ISO 8601 UTC.

## 4. Detection (all computed, no model)

**Deduplication (`dedup.py`).** `canonical_url` lowercases scheme and host, drops `www.`, fragments, trailing slashes and tracking parameters (`utm_*`, `at_medium`, `at_campaign`, `fbclid`, `gclid`, `ref`). Two documents are near-duplicates when the Jaccard similarity of their title token sets is at least 0.8 and they are published within 48 hours; the later one gets `dup_of` = the earlier one's id.

**Clustering (`cluster.py`).** TF-IDF vectors over title plus summary tokens (lower-cased, stopwords removed, tokens of length 3 or more, `idf = ln((N + 1) / (df + 1)) + 1`, L2-normalised). Documents are processed oldest first. Each joins the existing cluster whose centroid has the highest cosine similarity if that is at least `CLUSTER_THRESHOLD` (default 0.30) and the cluster's last document is within 72 hours; otherwise it starts a new cluster. A cluster becomes a `cluster` event when it has at least 2 non-duplicate documents from at least 2 distinct domains. Deterministic for a given input order.

**Anomaly scoring (`anomaly.py`).** Revised 2026-12-08 after the first real run (ADR-04-002). The first version counted GDELT coded rows; one article can produce dozens of rows, so a single hospital story in Fiji scored z = 27 and outranked everything. The volume measure is now **distinct articles** (`n_urls`, summed over the hour's four slots).

For each `(country, quad)` hourly series in `gdelt_agg` (quad is the CAMEO QuadClass: 1 verbal cooperation, 2 material cooperation, 3 verbal conflict, 4 material conflict), the newest complete hour is compared with the preceding hours:

- `observed` = distinct articles in the hour; baseline = the same count for each earlier complete hour
- `scale = max(1.4826 * MAD, sqrt(max(median, 1)))` (the square-root floor stops quiet series with MAD 0 from producing infinite scores)
- `volume_z = (observed - median) / scale`
- `tone_z = (mean_tone - median_tone) / max(1.4826 * MAD_tone, 0.5)`, over hours that have at least one article
- An `anomaly` event is raised only when all of these hold: the baseline has at least `MIN_BASELINE_HOURS` (24) points; `observed >= MIN_ARTICLES` (5); the hour's articles come from at least `MIN_DOMAINS` (3) distinct domains; and `volume_z >= Z_THRESHOLD` (3.5) or `tone_z <= -Z_THRESHOLD`.

Hours with no rows count as 0 once all four slots were fetched; hours with a missing slot are excluded from the baseline, not treated as 0. A URL that appears in two slots of one hour is counted twice; this small overcount is the same in the current hour and the baseline.

**Alerts.** USGS earthquakes of magnitude 6.0 or more, GDACS alerts at orange or red level and WHO outbreak notices become `alert` events with their single official source.

**Score.** `score = 100 * (1 - exp(-s))` where `s = 0.25 * max(volume_z, 0) + 0.15 * max(-tone_z, 0) + 0.2 * ln(1 + n_domains) + recency`, `recency = 0.5 * 0.5 ** (age_hours / 24)`. Documented so a reader can recompute any score.

**Synthesis (`synth.py`).** A list of sentences, each `{text, cites: [doc_id, ...]}`. Sentences are built from templates filled with computed numbers (observed count, baseline median, z-scores, number of articles and domains, top source titles). Every sentence must cite at least one stored document; a sentence with no valid citation is dropped. `synthesis_method` is `computed-template`.

**Optional model summary (`llm.py`).** Only when `ANTHROPIC_API_KEY` is set and the setting is on. The model receives only the event's stored sources and must return sentences with `[n]` citations; any sentence without a valid citation is discarded. Shown in a separate block labelled "Model-written summary" and never replaces the computed synthesis. Untested (no key was available).

## 5. Data labels

Each API item carries `data_label`: `live` (source fetched within twice its refresh interval), `cached` (older), `historical` (World Bank annual series, Treasury monthly), `delayed` (ECB daily reference rates), `estimated` (titles derived from a URL slug). No synthetic data ships in the app; fixtures exist only under `tests/`.

## 6. HTTP API (JSON, prefix `/api`)

| Method and path | Purpose |
|---|---|
| `GET /health` | status, schema version, counts, last fetch per source, ingest state |
| `GET /events` | filters `kind`, `country` (ISO3), `topic`, `q`, `since_hours`, `min_score`, `sort` (`score`, `recent`), `limit` (max 200), `offset`; returns `{total, items}` |
| `GET /events/{id}` | event, synthesis sentences, cited documents, baseline series, linked indicators |
| `GET /events/export?format=csv|json` | same filters as `/events`, as a download |
| `GET /documents` | filters `q`, `source`, `country`, `limit`, `offset` |
| `GET /countries` | per-country `{iso3, iso_num, name, n_events, max_score, max_volume_z}` for the map |
| `GET /countries/{iso3}` | indicators, 72-hour series per quad, recent events |
| `GET /sources` | each source: name, kind, licence, enabled, key needed, last fetch, items, `data_label` |
| `GET /ingest/status`, `POST /ingest` | background refresh state; trigger (limited to one per 60 s, returns 429 otherwise) |
| `GET /settings`, `PUT /settings` | refresh minutes, backfill hours, z threshold, cluster threshold, enabled sources, model summary toggle |

Errors use `{ "error": { "code", "message" } }` with a matching HTTP status.

## 7. Security

Binds to `127.0.0.1`. No authentication, because it is a single-user local tool; deploying it publicly needs auth first (see `SECURITY.md`). Outbound requests go only to an allow-list of source hosts. Feeds are parsed with `defusedxml`. All SQL is parameterised. Source links are rendered only when the scheme is `http` or `https`, with `rel="noopener noreferrer"`, and all source text is inserted as text, never HTML.

## 8. Ports

Backend and front end share port 8104 (one origin, no CORS). Port 5104 is reserved for this project and unused.

## 9. Response shapes (the contract between `app/api.py` and `web/`)

```jsonc
// GET /api/events -> { "total": 42, "items": [EventSummary] }
// EventSummary
{ "id": 7, "kind": "anomaly",            // anomaly | cluster | alert
  "title": "Material conflict coverage spike: Iran",
  "countries": [{"iso3": "IRN", "name": "Iran"}],
  "topic": "material-conflict",          // verbal-cooperation | material-cooperation | verbal-conflict | material-conflict | central-bank | disaster | health | general
  "first_seen": "2026-12-08T04:00:00Z", "last_seen": "2026-12-08T05:00:00Z",
  "score": 81.4, "volume_z": 5.2, "tone_z": -1.1,          // z values null for cluster and alert
  "observed": 34, "baseline_median": 9.0, "baseline_n": 47, // distinct articles in the hour; null for cluster and alert
  "n_docs": 12, "n_domains": 9, "data_label": "live" }

// GET /api/events/{id} -> EventSummary plus:
{ "synthesis": { "method": "computed-template",
                 "sentences": [ {"text": "…", "cites": [1, 2]} ] },   // cites are 1-based indexes into documents
  "model_summary": null,                    // or {"sentences":[…], "model":"…"} when enabled
  "documents": [ {"n": 1, "id": 311, "title": "…", "title_derived": true, "url": "https://…", "domain": "example.org",
                  "source_key": "gdelt", "source_name": "GDELT Events 2.0", "published_at": "…", "fetched_at": "…",
                  "tone": -4.2, "data_label": "live"} ],
  "series": [ {"bucket": "2026-12-08T04", "n_articles": 34, "n_events": 120, "mean_tone": -3.1, "is_current": true} ],  // n_articles is what is scored; empty for non-anomaly
  "indicators": [ {"country": "IRN", "code": "NY.GDP.MKTP.KD.ZG", "name": "GDP growth (annual %)", "period": "2025",
                   "value": 3.1, "unit": "%", "source_name": "World Bank", "data_label": "historical"} ],
  "score_parts": {"volume": 1.3, "tone": 0.17, "breadth": 0.46, "recency": 0.48} }

// GET /api/countries -> { "items": [ {"iso3":"IRN","iso_num":"364","name":"Iran","n_events":3,"max_score":81.4,"max_volume_z":5.2} ] }
// GET /api/countries/{iso3} -> { "iso3","name","indicators":[…], "series": {"1":[…],"2":[…],"3":[…],"4":[…]}, "events":[EventSummary] }
// GET /api/sources -> { "items": [ {"key":"gdelt","name":"…","kind":"events|feed|alerts|indicators","licence":"…","enabled":true,
//     "needs_key":false,"key_present":false,"key_env":null,"unlocks":null,   // for keyed sources: env variable name(s) and one line on what the key unlocks
//     "status":"ok|error|disabled|needs_key|never_run","last_fetch":"…","last_items":1026,"last_error":null,"data_label":"live","homepage":"https://…"} ] }
// GET /api/health -> { "status":"ok","version":"0.1.0","schema_version":1,"counts":{"documents":0,"events":0,"indicators":0},
//     "ingest":{"running":false,"phase":"idle","progress":0.0,"message":"","last_run":"…","next_run":"…","last_ok":true,"last_error":null},"baseline_hours":47 }
// GET /api/ingest/status -> the "ingest" object above.  POST /api/ingest -> 202 {"started":true} or 429 error
// GET /api/settings -> {"refresh_minutes":15,"backfill_hours":48,"z_threshold":3.5,"cluster_threshold":0.3,
//     "enabled_sources":["gdelt",…],"model_summary":false,"model_key_present":false}
// PUT /api/settings accepts any subset of those keys (not model_key_present); 422 with the error shape on bad values
// GET /api/documents -> { "total": n, "items": [document objects as above without "n"] }
```

## 10. As built: changes after review (2026-12-08)

- **Clustering input.** Documents whose derived title is only a domain name, or has fewer than 3 meaningful tokens, are excluded from clustering and near-duplicate matching (they produced false clusters). They are still stored and can be cited by anomalies.
- **Stage isolation.** Each stage of a refresh cycle (newest GDELT slot, feeds, indicators, backfill, detection) runs in its own error boundary, so detection always runs. A slot that fails to parse is retried up to 3 times, then marked failed; its hour is treated as incomplete.
- **URL validity.** Rows and feed items with malformed URLs are skipped and counted.
- **Tone-only anomalies** need at least `MIN_BASELINE_HOURS` tone samples.
- **Model summary.** The prompt asks for a JSON array of `{text, cites}`; a `[n]` marker fallback attributes each marker to the sentence it follows. The cache is keyed on the event's cited document ids.
- **Security.** A Host-header check rejects anything but `127.0.0.1`, `localhost`, `[::1]` and the configured host (400). Downloads over 20 MB and zip members over 50 MB are refused. Event ids are bounded (422 outside the range).
- **Scheduler.** Changing `refresh_minutes` reschedules the current wait.
- **Extra tables.** `gdelt_hour_domains` (distinct domains per series per hour, last 24 h) and `model_summaries`. Schema version 2.
- **Dependencies.** Runtime: `requirements.txt` / `requirements.lock`. Development adds pytest: `requirements-dev.txt` / `requirements-dev.lock`, installed by `./run.sh --dev`.
- **GDACS links** are upgraded from `http://` to `https://` on ingest.

## 11. As built: changes after the acceptance review (2026-12-08)

- **Response headers.** Every response carries a Content-Security-Policy (`default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; style-src 'self'; style-src-attr 'unsafe-inline'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`.
- **Cross-origin writes.** POST, PUT, PATCH and DELETE with an `Origin` whose host differs from the Host header return 403 `{"error":{"code":"forbidden",…}}`.
- **`min_score`** compares `ROUND(score)`, matching the whole-number score the list shows.
- **Event label.** An event with no linked document that has a real (not URL-derived) title is labelled `estimated`.
- **Anomaly `n_domains` and score** use the hour's distinct-domain count from `gdelt_hour_domains`, not the stored sample's. Section 4's breadth term `0.2·ln(1+n_domains)` means this count for anomalies.
- **Anomaly synthesis** says the counts come from GDELT's hourly aggregate and that the cited documents are a stored sample.
- **GDACS titles** have empty comma-separated entries collapsed.
- **Sources view** shows the number of GDELT rows dropped for unmapped country codes, read from `/api/health` `unknown_fips`.
