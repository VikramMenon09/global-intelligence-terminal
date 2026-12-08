# RESEARCH

All findings below come from calls and pages fetched on 2026-12-08 UTC.

## Question
Which public sources let a keyless local app detect world events computationally and tie them to evidence and economic context?

## Method
1. Listed candidates from the project brief plus obvious official feeds.
2. Called each endpoint with curl and recorded status, size and a sample.
3. Read the official documentation page for terms, authentication and limits where one was reachable.
4. Chose primaries that are keyless, machine-readable, permissively licensed and observed working.

## Findings
| Source | Observed | Decision |
|---|---|---|
| GDELT Events 2.0 export files | 200; 1,026 coded rows and 194 source URLs in one 15-minute file. Terms page: free for any use. | Primary event stream |
| GDELT DOC 2.0 API | 429 twice (one request per 5 s; the IP was shared with other clients) | Fallback, not used |
| Fed, ECB, Bank of England, UN News RSS | 200, 15 to 50 items each | Primary official feeds |
| USGS earthquakes, GDACS alerts, WHO outbreak news | 200 | Primary alert sources |
| World Bank Indicators v2 | 200, no key (docs confirm) | Primary indicators |
| ECB data API, US Treasury Fiscal Data | 200 | Primary indicators |
| IMF DataMapper | 403 bot wall | Unavailable; not worked around |
| IMF SDMX API | 200 for dataflow list only | Fallback, not integrated |
| FRED | API needs a key; keyless CSV timed out twice | Needs key |
| ReliefWeb | v1 gone (410); v2 needs approved appname (403) | Needs approval |
| ACLED | OAuth account required (403) | Needs account |
| US State Department RSS | 403 | Unavailable |
| SEC EDGAR, UN SDG API | 200 | Tested, not needed for this product |
| BBC world RSS | 200 | Rejected: reuse terms unclear for a product |

## Things that changed the design
- GDELT's pointer file ran ahead of the data: it named a file that returned 404, as did the slot before it. The ingester therefore derives slots from the clock and treats 404 as "not yet published".
- GDELT event rows carry no article title. Titles for those documents are derived from the URL slug and labelled `estimated` in the interface.
- GDELT codes are produced by automated coding of news text. They measure coverage, not ground truth, so anomalies are described as coverage spikes.

## Method choices for detection
- Robust z-score (median and MAD) instead of mean and standard deviation, because hourly news counts are heavy-tailed and one earlier spike would otherwise inflate the baseline. A square-root floor on the scale handles quiet series where MAD is 0.
- Leader clustering on TF-IDF cosine similarity: deterministic, explainable and adequate at a few thousand short texts; no embedding model to download on a disk with under 5 GB free.
- Limits of both are in `LIMITATIONS.md`; measured behaviour is in `MODEL_EVALUATION.md`.

## Not verified
Rate limits and licence wording for several sources were not found on the pages fetched; those fields say so.
