"""Templated synthesis: every sentence cites a stored document and numbers come from the inputs."""
from __future__ import annotations

import re

import pytest

from app.detect import synth
from app.detect.synth import _valid, synthesize

DOCS = [
    {"title": "Nigeria floods displace thousands", "domain": "bbc.com", "summary": "", "published_at": "2026-12-08T04:10:00Z",
     "title_derived": False},
    {"title": "Floods in Nigeria leave thousands homeless", "domain": "reuters.com", "summary": "", "published_at": "2026-12-08T04:20:00Z",
     "title_derived": False},
    {"title": "Thousands flee Nigeria floods", "domain": "apnews.com", "summary": "", "published_at": "2026-12-08T04:30:00Z",
     "title_derived": False},
    {"title": "Nigeria flood rescue continues", "domain": "bbc.com", "summary": "", "published_at": "2026-12-08T04:40:00Z",
     "title_derived": False},
]

ANOMALY = {"kind": "anomaly", "country_name": "Nigeria", "quad": 4, "bucket": "2026-12-08T04", "observed": 34,
           "baseline_median": 9.0, "baseline_n": 47, "volume_z": 5.2, "tone_z": -1.1, "mean_tone": -3.1,
           "tone_median": -1.2, "n_domains_hour": 9}

NUM = re.compile(r"-?\d+(?:\.\d+)?")


def test_anomaly_numbers_in_the_text_equal_the_inputs():
    s = synthesize(ANOMALY, DOCS)
    first = s[0]["text"].replace("2026-12-08 04:00", "")
    # observed 34, "9 distinct domains", baseline median 9.0, previous 47 hours, volume z 5.2
    assert NUM.findall(first) == ["34", "9", "9.0", "47", "5.2"]
    assert "34 distinct articles from 9 distinct domains with material conflict events located in Nigeria" in first
    assert "2026-12-08 04:00 UTC" in s[0]["text"]
    tone = s[1]["text"]
    assert NUM.findall(tone) == ["-3.1", "-1.2", "-1.1"]     # mean tone, baseline median, tone z
    stored = s[2]["text"]
    assert NUM.findall(stored) == ["4", "3"]                 # 4 stored articles from 3 distinct domains
    assert "“Nigeria floods displace thousands” (bbc.com)" in stored
    assert "“Floods in Nigeria leave thousands homeless” (reuters.com)" in stored


def test_anomaly_counts_are_attributed_to_the_gdelt_aggregate_and_the_cited_docs_to_a_sample():
    first = synthesize(ANOMALY, DOCS)[0]
    assert first["text"].startswith("GDELT's hourly aggregate counts 34 distinct articles")
    assert "stored sample of the counted articles" in first["text"]
    assert first["cites"] == [1, 2, 3]                         # still cites stored documents


def test_anomaly_without_tone_data_has_no_tone_sentence():
    ev = {**ANOMALY, "mean_tone": None}
    texts = [x["text"] for x in synthesize(ev, DOCS)]
    assert not any(t.startswith("Average tone") for t in texts)


def test_anomaly_flags_estimated_titles_when_any_title_is_derived():
    derived = [{**DOCS[0], "title_derived": True}] + DOCS[1:]
    texts = [x["text"] for x in synthesize(ANOMALY, derived)]
    assert any("derived from URL text and are estimates" in t for t in texts)
    assert not any("derived from URL" in x["text"] for x in synthesize(ANOMALY, DOCS))


@pytest.mark.parametrize("kind_event", [
    ANOMALY,
    {"kind": "cluster"},
    {"kind": "alert", "source_name": "WHO disease outbreak news", "facts": ["Severity: high", "Depth 10 km."]},
])
@pytest.mark.parametrize("n_docs", [1, 2, 3, 4])
def test_every_sentence_has_a_cite_that_resolves_to_a_supplied_document(kind_event, n_docs):
    docs = DOCS[:n_docs]
    sentences = synthesize(kind_event, docs)
    assert sentences, "a non-empty document list must yield at least one sentence"
    for s in sentences:
        assert s["text"].strip()
        assert s["cites"], f"sentence has no citation: {s}"
        assert all(isinstance(c, int) and 1 <= c <= n_docs for c in s["cites"]), s
        assert s["cites"] == sorted(set(s["cites"]))


@pytest.mark.parametrize("kind", ["anomaly", "cluster", "alert"])
def test_no_documents_means_no_sentences(kind):
    assert synthesize({**ANOMALY, "kind": kind}, []) == []


def test_unknown_kind_yields_nothing():
    assert synthesize({"kind": "mystery"}, DOCS) == []


def test_valid_drops_sentences_without_a_resolvable_citation():
    sentences = [
        {"text": "no cites", "cites": []},
        {"text": "cite out of range", "cites": [5]},
        {"text": "cite zero", "cites": [0]},
        {"text": "cite wrong type", "cites": ["1"]},
        {"text": "good, with duplicates and a bad one", "cites": [2, 1, 2, 9]},
        {"text": "", "cites": [1]},
    ]
    assert _valid(sentences, 2) == [{"text": "good, with duplicates and a bad one", "cites": [1, 2]}]


def test_alert_sentences_carry_facts_verbatim_and_the_source_summary():
    doc = {"title": "M 6.1 - 10 km N of Somewhere", "domain": "earthquake.usgs.gov", "summary": "Magnitude 6.1 earthquake.",
           "published_at": "2026-12-08T01:00:00Z", "title_derived": False}
    s = synthesize({"kind": "alert", "source_name": "USGS", "facts": ["USGS magnitude 6.1", "Depth 10 km"]}, [doc])
    assert [x["text"] for x in s] == [
        "USGS published: “M 6.1 - 10 km N of Somewhere”.",
        "USGS magnitude 6.1.",
        "Depth 10 km.",
        "Summary from the source: Magnitude 6.1 earthquake.",
    ]
    assert all(x["cites"] == [1] for x in s)


def test_alert_summary_is_cut_at_280_characters():
    doc = {**DOCS[0], "summary": "x" * 400}
    s = synthesize({"kind": "alert", "source_name": "WHO", "facts": []}, [doc])
    summary = s[-1]["text"]
    assert summary.startswith("Summary from the source: ")
    body = summary[len("Summary from the source: "):]
    assert len(body) == 280 and body.endswith("…")


def test_cluster_counts_come_from_the_documents():
    s = synthesize({"kind": "cluster"}, DOCS)
    assert s[0]["text"] == "4 articles from 3 distinct domains report overlapping content."
    assert s[0]["cites"] == [1, 2, 3]
    assert s[-1]["cites"] == [4]              # "Most recent" cites the last document


def test_long_titles_are_truncated_in_quotes():
    long = {**DOCS[0], "title": "w" * 300}
    text = synthesize({"kind": "alert", "source_name": "X", "facts": []}, [long])[0]["text"]
    assert text.endswith("…”.") and len(text) < 160


def test_method_name_matches_the_spec():
    assert synth.METHOD == "computed-template"
