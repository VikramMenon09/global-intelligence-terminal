# PRD: Global Intelligence Terminal

## Problem
Headline feeds show what was published, not what changed. An analyst wants to know where coverage or official activity is unusual right now, why the system thinks so, and which sources back it.

## Users
A single analyst on their own machine: researcher, student, journalist or risk watcher.

## What it does
1. Ingests official feeds (central banks, UN News, WHO outbreak notices, USGS earthquakes, GDACS disaster alerts) and GDELT's 15-minute coded event files.
2. Removes duplicates, clusters related documents, and scores each country's hourly event volume and tone against its own recent baseline.
3. Shows detected events ranked by a documented score, each with its evidence: source links, the baseline series, the numbers behind the score, and the country's economic indicators (World Bank, ECB, US Treasury).
4. Writes a short computed synthesis where every sentence cites stored sources.
5. Lets the user filter by country, kind and topic, search, view a world map, export to CSV or JSON, and change thresholds and sources.

## Not in scope
Forecasting, trading or policy advice, user accounts, paid or licensed news, scraping article bodies.

## Acceptance
- `./run.sh` starts the app on port 8104 with no keys.
- Events from data ingested in the current run appear with working source links and a freshness label.
- Unit tests with known answers pass for deduplication, clustering and anomaly scoring; ingestion integration tests pass.
- Every synthesis sentence resolves to at least one stored document.
- Keyed sources (FRED, ACLED, ReliefWeb) and the model summary are visibly off, with the reason shown.

