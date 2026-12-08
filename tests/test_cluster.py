"""TF-IDF leader clustering (ARCHITECTURE.md section 4)."""
from __future__ import annotations

import math
import random

import pytest

from app.detect.cluster import _vectors, cluster_documents

H = 3600.0


def doc(i, title, hours, domain, summary="", derived=False):
    return {"id": i, "title": title, "summary": summary, "domain": domain, "ts": hours * H, "title_derived": derived}


# Three stories with no vocabulary in common, plus two unrelated singletons.
STORIES = [
    # story A: Nigeria floods (4 domains)
    doc(1, "Nigeria floods displace thousands", 0.0, "bbc.com"),
    doc(2, "Floods displace thousands in Nigeria", 1.0, "reuters.com"),
    doc(3, "Thousands displaced as Nigeria floods worsen", 2.0, "aljazeera.com"),
    doc(4, "Nigeria floods: thousands flee homes", 3.0, "apnews.com"),
    # story B: Fed rate cut (3 domains)
    doc(5, "Federal Reserve cuts interest rates quarter point", 0.5, "federalreserve.gov"),
    doc(6, "Fed cuts interest rates by quarter point", 1.5, "ft.com"),
    doc(7, "Federal Reserve lowers interest rates, quarter point cut", 2.5, "cnbc.com"),
    # story C: Peru earthquake (3 domains)
    doc(8, "Strong earthquake strikes coastal Peru", 1.0, "usgs.gov"),
    doc(9, "Earthquake strikes coastal Peru, buildings damaged", 2.0, "elcomercio.pe"),
    doc(10, "Peru earthquake damages coastal buildings", 3.0, "reuters.com"),
    # singletons
    doc(11, "Tennis champion announces retirement", 1.0, "espn.com"),
    doc(12, "Telescope captures distant galaxy cluster", 2.0, "nasa.gov"),
]


def members(result):
    return sorted(sorted(c["doc_ids"]) for c in result)


def test_three_stories_and_two_singletons_give_exactly_three_clusters():
    result = cluster_documents(STORIES)
    assert members(result) == [[1, 2, 3, 4], [5, 6, 7], [8, 9, 10]]


def test_cluster_fields_domains_order_and_times():
    result = {min(c["doc_ids"]): c for c in cluster_documents(STORIES)}
    a = result[1]
    assert a["doc_ids"] == [1, 2, 3, 4]                       # oldest first
    assert a["domains"] == ["aljazeera.com", "apnews.com", "bbc.com", "reuters.com"]
    assert a["first_ts"] == 0.0 and a["last_ts"] == 3 * H
    assert a["representative_id"] in a["doc_ids"]
    assert result[5]["domains"] == ["cnbc.com", "federalreserve.gov", "ft.com"]


def test_singletons_never_appear():
    ids = {i for c in cluster_documents(STORIES) for i in c["doc_ids"]}
    assert 11 not in ids and 12 not in ids


def test_two_documents_from_one_domain_do_not_form_an_event():
    docs = [doc(1, "Nigeria floods displace thousands", 0, "bbc.com"),
            doc(2, "Floods displace thousands in Nigeria", 1, "bbc.com")]
    assert cluster_documents(docs) == []
    # the domain rule is the only reason: relaxing it yields the cluster
    assert members(cluster_documents(docs, min_domains=1)) == [[1, 2]]


def test_a_cluster_needs_at_least_two_documents():
    assert cluster_documents([doc(1, "Nigeria floods displace thousands", 0, "bbc.com")], min_domains=1) == []


def test_documents_more_than_72_hours_apart_do_not_join():
    a = doc(1, "Nigeria floods displace thousands", 0, "bbc.com")
    b = doc(2, "Nigeria floods displace thousands", 73, "reuters.com")
    assert cluster_documents([a, b]) == []


def test_documents_72_hours_apart_or_less_do_join():
    a = doc(1, "Nigeria floods displace thousands", 0, "bbc.com")
    assert members(cluster_documents([a, doc(2, "Nigeria floods displace thousands", 71, "reuters.com")])) == [[1, 2]]
    assert members(cluster_documents([a, doc(2, "Nigeria floods displace thousands", 72, "reuters.com")])) == [[1, 2]]


def test_the_window_is_measured_from_the_clusters_last_document():
    # 0 h -> 60 h -> 120 h: each step is inside 72 h even though first and last are 120 h apart
    docs = [doc(1, "Nigeria floods displace thousands", 0, "bbc.com"),
            doc(2, "Nigeria floods displace thousands", 60, "reuters.com"),
            doc(3, "Nigeria floods displace thousands", 120, "apnews.com")]
    assert members(cluster_documents(docs)) == [[1, 2, 3]]


def test_a_late_document_starts_a_new_cluster_instead_of_joining_a_stale_one():
    docs = [doc(1, "Nigeria floods displace thousands", 0, "bbc.com"),
            doc(2, "Nigeria floods displace thousands", 1, "reuters.com"),
            doc(3, "Nigeria floods displace thousands", 200, "apnews.com"),
            doc(4, "Nigeria floods displace thousands", 201, "aljazeera.com")]
    assert members(cluster_documents(docs)) == [[1, 2], [3, 4]]


def test_same_input_gives_identical_output_twice():
    assert cluster_documents(STORIES) == cluster_documents(STORIES)


def test_output_does_not_depend_on_input_order():
    expected = cluster_documents(STORIES)
    shuffled = STORIES[:]
    random.Random(7).shuffle(shuffled)
    assert cluster_documents(shuffled) == expected


def test_threshold_controls_how_loose_a_cluster_is():
    # docs 1 and 2 of a two-document corpus have cosine 0.2606 (see the idf test below)
    docs = [doc(1, "alpha beta gamma", 0, "a.com"), doc(2, "alpha delta", 1, "b.com")]
    assert cluster_documents(docs, threshold=0.25) != []
    assert cluster_documents(docs, threshold=0.27) == []


# ---------------------------------------------------------------- idf by hand

def test_idf_formula_on_a_tiny_corpus_by_hand():
    # corpus N = 2:  d1 = "alpha beta gamma",  d2 = "alpha delta"
    # df: alpha 2, beta 1, gamma 1, delta 1
    # idf = ln((N+1)/(df+1)) + 1:
    #   alpha: ln(3/3) + 1 = 1.0
    #   beta, gamma, delta: ln(3/2) + 1 = 0.405465 + 1 = 1.405465
    # d1 raw (tf 1 each): alpha 1.0, beta 1.405465, gamma 1.405465
    #   norm = sqrt(1 + 2 * 1.405465^2) = sqrt(1 + 3.950664) = 2.225009
    #   -> alpha 0.449436, beta 0.631667, gamma 0.631667
    # d2 raw: alpha 1.0, delta 1.405465 ; norm = sqrt(1 + 1.975332) = 1.724915
    #   -> alpha 0.579739, delta 0.814802
    docs = [doc(1, "alpha beta gamma", 0, "a.com"), doc(2, "alpha delta", 1, "b.com")]
    v1, v2 = _vectors(docs)
    assert v1["alpha"] == pytest.approx(0.449436, abs=1e-5)
    assert v1["beta"] == pytest.approx(0.631667, abs=1e-5)
    assert v1["gamma"] == pytest.approx(0.631667, abs=1e-5)
    assert v2["alpha"] == pytest.approx(0.579739, abs=1e-5)
    assert v2["delta"] == pytest.approx(0.814802, abs=1e-5)
    # vectors are L2-normalised
    assert math.sqrt(sum(x * x for x in v1.values())) == pytest.approx(1.0)
    assert math.sqrt(sum(x * x for x in v2.values())) == pytest.approx(1.0)
    # cosine = 0.449436 * 0.579739 = 0.260556 (the only shared term is alpha)
    assert sum(v1[t] * v2.get(t, 0.0) for t in v1) == pytest.approx(0.260556, abs=1e-5)


def test_term_frequency_scales_the_weight_before_normalising():
    # N = 2: d1 = "alpha alpha beta", d2 = "beta gamma"; df alpha 1, beta 2, gamma 1
    # idf alpha = ln(3/2)+1 = 1.405465 ; idf beta = ln(3/3)+1 = 1.0
    # d1 raw: alpha = 2 * 1.405465 = 2.810930, beta = 1.0 ; norm = sqrt(7.901 + 1) = 2.983457
    #   -> alpha 0.942155, beta 0.335176
    v1, _ = _vectors([doc(1, "alpha alpha beta", 0, "a.com"), doc(2, "beta gamma", 1, "b.com")])
    assert v1["alpha"] == pytest.approx(0.942155, abs=1e-5)
    assert v1["beta"] == pytest.approx(0.335176, abs=1e-5)


def test_summary_tokens_count_toward_the_vector_and_stopwords_do_not():
    v, = _vectors([doc(1, "alpha", 0, "a.com", summary="beta the and of")])
    assert set(v) == {"alpha", "beta"}


def test_documents_with_no_usable_tokens_never_cluster():
    docs = [doc(1, "the and of", 0, "a.com"), doc(2, "the and of", 1, "b.com")]
    assert cluster_documents(docs) == []
