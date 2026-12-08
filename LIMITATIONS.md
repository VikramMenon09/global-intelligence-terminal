# LIMITATIONS

## What the signals mean
- **Anomalies measure news coverage, not events on the ground.** A spike means more articles than usual were machine-coded to a country and class in one hour.
- **GDELT coding is noisy.** Seen on 2026-12-08: a "material conflict, Mexico" spike whose stored sources were mostly US immigration and crime stories that mention Mexico. Location and class errors like this are expected.
- **Small-country bias remains.** Series with a baseline median of 0 or 1 cross the threshold with only 5 to 8 articles (Fiji and Indonesia ranked top that day). Requiring 5 articles from 3 domains reduced this (22 anomalies fell to 6) but did not remove it.
- **Short baseline.** 48 hours by default. Time-of-day patterns are not modelled, so a country's normal morning news cycle can look like a spike. Only one live hour was examined.
- **Only the newest complete hour is scored.** There is no history of past anomalies beyond what was detected while the app ran.
- **A URL seen in two 15-minute files of one hour is counted twice** in both the current hour and the baseline.

## Content
- **GDELT gives no headlines.** Titles for those articles are derived from the URL and labelled as estimates; some read badly.
- **Clusters use word overlap,** so generic titles can cluster loosely (one cluster was titled "Middle east"). There is no entity recognition and no multilingual handling beyond what URLs happen to contain.
- **Article text is never fetched.** The synthesis is built from counts, titles and source metadata only.
- **The synthesis is templated.** It is accurate to the stored numbers but reads mechanically.
- **Official feeds are few and Western-weighted** (Fed, ECB, Bank of England, UN, WHO, USGS, GDACS).

## Not built or not run
- FRED, ACLED and ReliefWeb fetchers are not written (credentials needed); they appear as "needs key".
- The model-written summary has never been run (no key).
- The Dockerfile has never been built.
- The launcher's fallback path without `uv` was run once (2026-12-08, Python 3.15.0, served 242 events about 18 s after launch); the project's own environment and the test suite use Python 3.13.
- The earthquake alert path had no live magnitude 6+ case.
- No authentication, so not safe to expose beyond localhost.
- No accuracy evaluation against a labelled set of real events exists; see `MODEL_EVALUATION.md`.
- Only Chromium was used for browser checks.

## Small known defects
- Event ids are regenerated for clusters, so a bookmarked cluster link can stop resolving; the UI then says the event is no longer in the results.
- Weak two-document clusters with vague titles remain.
- The map colours by fixed score bands, so most countries share two colours.

## Added after the acceptance review (2026-12-08)
- GDELT rows whose country code has no ISO3 mapping (seen: OS, RB, OC, NT) are dropped from every count and baseline. The running total is shown under the table in the Sources view and in `/api/health` (`unknown_fips`). Which places those codes stand for has not been checked.
- An anomaly's article count, domain count and baseline come from GDELT's hourly aggregate. The cited documents are a stored sample of the counted articles, and GDELT's geocoding means some of them are off-topic for the country named.
- A cluster whose every source title was derived from a URL is labelled `estimated`, because its own title is built from those guesses. In a fresh run on 2026-12-08 that was 98 of the first 100 clusters.
- Anomaly events created before this change keep the older wording and a domain count taken from the stored sample until they age out (14 days).
- An acceptance review scored Model performance 40 and Deployment readiness 30 of 100: no labelled set exists, Docker and CI were never run, and there is no login.
