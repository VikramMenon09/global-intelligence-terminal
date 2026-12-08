# DATA_SOURCES

Retrieved by the app itself on each run; nothing is bundled. Counts are from the run of 2026-12-08 (UTC). No synthetic data is used outside `tests/fixtures/`.

| Key | Source | URL | What is taken | Label in app | Licence as stated by the source | Stored on 2026-12-08 |
|---|---|---|---|---|---|---|
| `gdelt` | GDELT Events 2.0 | `https://data.gdeltproject.org/gdeltv2/{slot}.export.CSV.zip` | Coded events: class, tone, country, source URL | `live`; titles `estimated` | GDELT terms: free for any academic, commercial or governmental use | 11,917 documents; hourly aggregates for 46 complete hours |
| `fed` | Federal Reserve press releases | `https://www.federalreserve.gov/feeds/press_all.xml` | Title, link, date | `live` | US government publication (wording not verified) | 14 documents |
| `ecb_press` | ECB press and speeches | `https://www.ecb.europa.eu/rss/press.html` | Title, link, date | `live` | ECB reuse policy (wording not verified) | 15 |
| `boe` | Bank of England news | `https://www.bankofengland.co.uk/rss/news` | Title, link, date | `live` | Bank of England terms (wording not verified) | 14 |
| `un_news` | UN News | `https://news.un.org/feed/subscribe/en/news/all/rss.xml` | Title, summary, link, date | `live` | UN terms of use (wording not verified) | 30 |
| `usgs` | USGS earthquakes M4.5+ | `https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson` | Magnitude, place, time, coordinates | `live` | US government public domain (wording not verified) | 15 |
| `gdacs` | GDACS disaster alerts | `https://www.gdacs.org/xml/rss.xml` | Alert level, country, type, coordinates | `live` | Stated in the feed's copyright field | 130 |
| `who` | WHO Disease Outbreak News | `https://www.who.int/api/news/diseaseoutbreaknews` | Title, date, link | `live` | WHO terms of use (wording not verified) | 7 |
| `worldbank` | World Bank Indicators v2 | `https://api.worldbank.org/v2/country/all/indicator/{code}` | GDP growth, inflation, unemployment, latest value per country | `historical` | CC BY 4.0 per World Bank open data (wording not verified) | part of 600 indicator rows |
| `ecb_fx` | ECB euro reference rate | `https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A` | Last 5 daily USD/EUR rates | `delayed` | ECB reuse policy | 5 rows |
| `treasury` | US Treasury Fiscal Data | `https://api.fiscaldata.treasury.gov/.../avg_interest_rates` | Average rates on Bills, Notes, Bonds | `historical` | US government open data | 3 rows |

## Processing and quality
- **Cleaning:** URLs canonicalised; dates parsed to UTC ISO 8601; GDELT rows without a country are skipped; GDELT country codes (FIPS 10-4) are mapped to ISO3 and unmapped codes are counted in `/api/health` (`unknown_fips`), never guessed.
- **Deduplication:** exact by canonical URL, near-duplicate by title similarity (see `ARCHITECTURE.md` section 4).
- **Missing data:** an hour is "complete" only when all four 15-minute files were fetched; incomplete hours are left out of baselines instead of being counted as zero.
- **Incremental updates:** every fetched GDELT slot is recorded, so restarts download nothing twice (checked: a restart on an existing database downloaded no slots).
- **Retention:** GDELT documents not attached to an event are pruned after 36 hours; aggregates are kept.
- **Provenance:** every document row keeps its source key, original URL and fetch time; every fetch attempt is in `fetch_log` with its HTTP status.
- **Known quality issues:** GDELT is machine-coded from news text. Location and event class can be wrong, and one article can be attributed to several countries. See `LIMITATIONS.md`.

## Not used
ReliefWeb, ACLED and FRED need credentials. IMF DataMapper and the State Department feed blocked this machine. BBC RSS was rejected on reuse terms. Details in `API_INTEGRATIONS.md`.
