# TEST_REPORT

Date: 2026-12-08 (UTC). Everything below was run on that date unless marked otherwise.

## Automated tests
Command: `.venv/bin/python -m pytest -q` → **`542 passed, 1 warning in 8.12s`** (the warning is a Starlette deprecation notice). No network is used; every test runs on a temporary database.

| File | Tests | Covers |
|---|---|---|
| `test_text.py` | 61 | URL canonicalisation, slug titles, tokenising, dates |
| `test_dedup.py` | 14 | Jaccard 0.8 and 48-hour boundaries |
| `test_cluster.py` | 16 | Exact cluster membership on a fixture, idf formula, determinism |
| `test_anomaly.py` | 32 | Hand-computed median, MAD, scale and z; every "not raised" rule; tone |
| `test_synth.py` | 25 | Every sentence cited; numbers equal inputs |
| `test_countries.py` | 51 | Country code table |
| `test_llm.py` | 14 | Inert without a key; uncited sentences dropped |
| `test_sources.py` | 44 | Parsers against payloads recorded from the real feeds |
| `test_gdelt.py` | 33 | Aggregation totals counted independently from a real export file; 404 handling |
| `test_http.py` | 39 | Allow-list, redirects, retries, size cap |
| `test_pipeline.py` | 18 | End-to-end on fixtures, idempotent re-runs, baseline rules |
| `test_api.py` | 115 | Every endpoint, validation, pagination, export, rate limit |
| `test_security.py` | 59 | Hostile search strings, traversal, XML entity attack, forged Host header |
| `test_config_db.py` | 21 | Config validation, migrations |

Expected values in the known-answer tests were computed by hand from the formulas in `ARCHITECTURE.md` and the arithmetic is written in the test comments. The code was also mutated 41 ways in a scratch copy; every applicable mutation was caught by a test (not re-run).

One test failed on first run and exposed a real gap: GDACS report links were stored as `http://`. Fixed in `app/sources/gdacs.py`; the suite then passed.

## Clean-checkout launch (the acceptance check)
`git clone` of the committed repo into a temporary folder, no `.env`, then `./run.sh`:
- `./run.sh --check` printed `CHECK OK`, schema version 2, no optional keys present.
- Serving and first ingest complete after **25 s** (`last_ok: true`).
- 12,012 documents, 245 events (7 anomalies, 234 clusters, 4 alerts), 600 indicator rows, 45 baseline hours.
- All 11 keyless sources `ok`; FRED, ACLED, ReliefWeb `needs_key`.
- The first source link of each of the top four events and one GDACS report link returned HTTP 200.
- CSV export returned `text/csv` with a `Content-Disposition` filename and a header row.

## Browser checks (built-in Chromium, 1280×800 and 375×812, real data)
Manual checks:
- Event list, anomaly detail with baseline chart, cluster detail with 29 sources; links carry `rel="noopener noreferrer"` and open in a new tab.
- Clicking a citation moved focus to and highlighted the matching source.
- Sources view shows status, last fetch, items, licence and label for each source.
- Phone width: no horizontal scroll (`scrollWidth` 375); compact header; detail as a full panel.
- Console: no errors from the app. Logged network errors were deliberate (422 and 429 tests, a stopped server) plus one expected 404 for an event that no longer existed after switching databases.

UI checks: filters, search, country picker, map click filter, keyboard shortcuts and tab order, settings save and rejection of bad values with the server's message, refresh with 429 handling, empty and error states, light theme, load-more race reproduced then fixed, open event reloads after a refresh.

Screenshots with real data: 9 files, not included in this repository. Early screenshots were taken against a mock API; their content was invented.

## Independent code review
A review read all of `app/` and `web/js/`. It found the statistics, citation mapping, country table, SQL and outbound allow-list correct, and reported 10 defects. All were fixed and re-checked: malformed URLs can no longer stall the pipeline; clusters built from domain-only titles are gone (248 clusters fell to 224); citation parsing for the optional model summary; false country matches such as "Northern Ireland"; forged Host header now returns 400; settings changes reschedule the refresh; stale detail after refresh; stuck "Load more"; oversized event id returns 422; pytest removed from runtime dependencies.

## Not tested
- The optional model summary against a real model (no key).
- Docker build; the GitHub Actions workflow (never pushed).
- The earthquake alert path with a real magnitude 6+ event; a real failed ingest cycle in the UI.
- An actual file save from the export buttons (the test browser does not save downloads; the HTTP response was checked instead).
- Firefox, Safari, screen readers, automated accessibility tools.
- Load, long-running stability (the app ran for about 40 minutes in total), concurrency stress.
- Coverage percentage (no coverage tool installed).

## Acceptance round (2026-12-08)

- Suite after the fixes: `.venv/bin/python -m pytest -q` gave `577 passed, 1 warning in 4.86s` (542 before; 24 export tests, 4 known-issue tests and 7 tests for the fixes were added; no xfail or skip remains).
- Launcher without `uv`: fresh clone, `uv` removed from PATH, Python 3.15.0. `./run.sh --check` exited 0; `./run.sh --port 8114` answered `/api/health` within 5 s and served 242 events about 18 s after launch.
- Independent acceptance review, on its own fresh clone: healthy in 5 s, fully ingested in 24 s (12,012 documents, 245 events); 11 of 11 source links returned 200; all 245 events had citations resolving to stored documents; one anomaly's volume z, tone z and score were recomputed by hand from SQLite and matched (5.396 against 5.4 shown; 91.6). Decision: functional with documented limitations.
- The six findings (all minor) and two test findings were fixed: security headers, cross-origin write refusal, `min_score` on the rounded score, `estimated` label on URL-titled clusters, aggregate wording in anomaly syntheses, the hour's domain count for anomalies, blank names in GDACS titles, and a dropped-rows note in the Sources view.
- Re-check on another fresh clone of commit `76a5076` (2026-12-08 07:18 UTC): 12,037 documents, 245 events (3 anomalies, 238 clusters, 4 alerts). Headers present; `Origin: http://evil.example` on POST gave 403; forged Host gave 400; an event scored 92.6 was returned for `min_score=93` and not for 94; the drought alert title had no blank names; three source links (GDACS, WHO, an Australian news site) returned 200. Chromium at 1280 px and 375 px: no script errors, no policy violations, no failed requests, `scrollWidth` 375 on phone.
- Correction to the console line above: the browser pane keeps console entries from earlier page loads, so "no errors from the app" was checked this time with in-page error and policy-violation listeners across four views, not from the console log.
- Event counts differ between runs (7, 2 and 3 anomalies in three runs) because detection looks at the newest complete hour.
- Still untested: the optional model summary, Docker, the CI workflow, a real magnitude 6+ alert, a file actually saved from the export buttons, Firefox and Safari, long-running stability, detector accuracy.
