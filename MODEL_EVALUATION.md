# MODEL_EVALUATION

There is no trained model in this product. "Model" here means the three computed detectors. **No precision or recall figures exist**, because there is no labelled set of true events to score against; nothing below should be read as an accuracy claim.

## What was verified
| Detector | Verified | How |
|---|---|---|
| Deduplication | Implements the stated rule exactly | Known-answer tests at the 0.8 and 48-hour boundaries |
| Clustering | Implements the stated rule; deterministic | Fixture of 3 stories and 2 singletons with exact expected groups |
| Anomaly scoring | Implements the stated statistic | Hand-computed z-scores (e.g. 16/4.4478 = 3.5973; zero baseline with 8 articles gives 8.0) |
| Synthesis | Every sentence cites a stored document | Tests, plus a database check over 258 live events that found 0 invalid citations (review) |

## What real data showed (2026-12-08, one hour examined)
| Observation | Number |
|---|---|
| Country-class series evaluated | 264 |
| Series with at least 5 articles | 71 |
| Anomalies, first version (counting coded rows) | 22, led by a single Fiji hospital story coded as 27 rows |
| Anomalies after switching to distinct articles from 3+ domains | 6 (7 on a later run, including China: 54 articles vs a median of 26) |
| Clusters before removing domain-only titles | 248, of which review identified 9 (3.6%) as junk |
| Clusters after | 224 |

Two design errors were found by looking at real output and corrected: the volume measure (ADR-04-002) and the domain-title clusters.

## Qualitative reading of the output
- Strong clusters are real stories: an attack at the Reko Diq mine (29 articles, 19 domains), Zelensky's UK visit (21 domains), an MH370 search update.
- Weak clusters remain: two-document groups with vague derived titles ("Mondays final word", "Day history december 7").
- Anomalies are plausible as coverage spikes but several are driven by a handful of articles in countries with near-zero baselines, and GDELT's location coding misattributes some (see `LIMITATIONS.md`).

## What a proper evaluation needs
1. A labelled set: for a sample of hours, human judgement of which flagged items are real, distinct events.
2. Several days of stored output, to measure false-alarm rates by hour of day and by country size.
3. A comparison with a human-coded source such as ACLED (needs an account).
None of this was done.

## Optional model summary
Never run. No quality, cost or latency figures exist for it.
