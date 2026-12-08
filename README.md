# Global Intelligence Terminal

A local analyst terminal that finds what is unusual in world news coverage and official announcements right now, and shows the evidence behind each finding. Detection is computed (deduplication, clustering, robust anomaly scores); no language model is needed to run it.

## Start
```bash
./run.sh
```
Then open http://127.0.0.1:8104. No API keys are needed. The first start installs dependencies into `.venv`, creates the database, fetches the last 48 hours of data and was serving events about 25 seconds later on the development machine. Needs macOS or Linux with `uv` or Python 3.11+.

Other commands: `./run.sh --check` (validate and exit), `./run.sh --port 8110`, `./run.sh --dev` then `.venv/bin/python -m pytest -q` (577 tests).

## What you see
- **Anomaly:** a country and event class whose hourly count of distinct articles (from GDELT) is far above its own recent baseline. Needs at least 5 articles from 3 domains and a robust z-score of 3.5.
- **Cluster:** related documents from at least two domains that share wording.
- **Alert:** an official notice (magnitude 6+ earthquake, orange or red GDACS alert, WHO outbreak notice).

Each event shows why it was flagged, the baseline chart, a computed synthesis in which every sentence cites stored sources, the numbered source list with links, and the country's economic indicators. Every item carries a data label: `live`, `cached`, `historical`, `delayed` or `estimated`.

Views: Events (list, filters, map, detail), Sources (status of every feed), Documents (search), Country. Export to CSV or JSON. Settings for refresh interval, thresholds and sources. Keyboard: `/` search, `j`/`k` move, `Enter` open, `g e`/`g s`/`g d` switch view, `?` help.

## Data sources
Eleven keyless sources: GDELT Events 2.0, Federal Reserve, ECB, Bank of England and UN News feeds, USGS earthquakes, GDACS alerts, WHO outbreak news, World Bank indicators, ECB reference rates, US Treasury rates. Details in `DATA_SOURCES.md`. FRED, ACLED and ReliefWeb appear as "needs key" and are not fetched.

## Read before trusting it
Anomalies measure news coverage as machine-coded by GDELT, not events on the ground, and small countries are over-represented. See `LIMITATIONS.md`. The app has no login and must stay on localhost.

## Documents
`PRD.md` what and why · `ARCHITECTURE.md` design, formulas and API contract · `RESEARCH.md` source research · `API_INTEGRATIONS.md` and `DATA_SOURCES.md` · `MODEL_EVALUATION.md` · `TEST_REPORT.md` · `SECURITY.md` · `DEPLOYMENT.md` · `LIMITATIONS.md` · `PROJECT_STATUS.md`

## Layout
`app/` backend (FastAPI, SQLite) · `web/` front end (plain ES modules, vendored D3) · `tests/` pytest suite with recorded real payloads · `data/` database (created at run time, not in git)
