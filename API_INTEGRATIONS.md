# API_INTEGRATIONS

"Integrated" here means the running app fetched and stored data from it on 2026-12-08.

| Status | Sources |
|---|---|
| Integrated (11) | GDELT Events 2.0, Fed RSS, ECB RSS, Bank of England RSS, UN News RSS, USGS earthquakes, GDACS, WHO outbreak news, World Bank, ECB data API, US Treasury Fiscal Data |
| Endpoint tested, not used (4) | GDELT DOC 2.0 (429 both times), IMF SDMX (dataflow list only), UN SDG API, SEC EDGAR |
| Authentication required (3) | FRED (API key), ACLED (account, OAuth), ReliefWeb (pre-approved appname) |
| Unavailable from this machine (2) | IMF DataMapper (403 bot wall), US State Department RSS (403) |
| Rejected (1) | BBC world RSS (reuse terms) |

None is marked "validated": no independent cross-check of the values against a second source was done.

## How integrations behave
- One shared HTTP client: fixed User-Agent, 25 s timeout, host allow-list, up to 2 retries with backoff on 5xx and timeouts only, never on 4xx.
- GDELT: slots are derived from the clock, newest first; a 404 means "not published yet" and is retried on the next cycle. At most 4 downloads run at once.
- A failing source does not stop the others. Its error appears in the Sources view and in `fetch_log`.
- Indicators refresh at most once every 24 hours.

## Keys the app can use later
| Variable | Unlocks | How to get it | Built? |
|---|---|---|---|
| `FRED_API_KEY` | FRED macro series on country pages | Free account at fred.stlouisfed.org | Listed only; fetcher not written |
| `ACLED_EMAIL`, `ACLED_TOKEN` | Human-coded conflict events | Register at acleddata.com | Listed only; fetcher not written |
| `RELIEFWEB_APPNAME` | Humanitarian reports | Request at apidoc.reliefweb.int | Listed only; fetcher not written |
| `ANTHROPIC_API_KEY` | Optional model-written summary beside the computed synthesis | console.anthropic.com | Code written; never run (no key) |
