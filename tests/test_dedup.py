"""Near-duplicate detection (ARCHITECTURE.md section 4): Jaccard >= 0.8 on title tokens within 48 h."""
from __future__ import annotations

import pytest

from app.detect.dedup import canonical_url, find_near_duplicates, jaccard

H = 3600.0


def doc(i, title, hours):
    return {"id": i, "title": title, "ts": hours * H}


def test_jaccard_known_answers():
    # {a,b,c} & {b,c,d} = {b,c} (2); union = {a,b,c,d} (4); 2/4
    assert jaccard({"a", "b", "c"}, {"b", "c", "d"}) == 0.5
    assert jaccard({"a"}, {"a"}) == 1.0
    assert jaccard({"a"}, {"b"}) == 0.0
    assert jaccard(set(), set()) == 0.0


def test_exact_canonical_duplicates_share_one_key():
    a = "https://www.example.com/a/?utm_source=x"
    b = "HTTPS://example.com/a#top"
    assert canonical_url(a) == canonical_url(b) == "https://example.com/a"


def test_near_duplicate_above_threshold_marks_later_as_dup_of_earlier():
    # tokens(1) = earthquake strikes coastal peru overnight (5)
    # tokens(2) = the same five + "reports" (6); 5 / 6 = 0.833 >= 0.8
    docs = [doc(1, "Earthquake strikes coastal Peru overnight", 0),
            doc(2, "Earthquake strikes coastal Peru overnight reports", 1)]
    assert find_near_duplicates(docs) == {2: 1}


def test_jaccard_exactly_at_threshold_is_a_duplicate():
    # tokens(1) = fed holds rates steady (4); tokens(2) = + wednesday (5); 4 / 5 = 0.8 -> merged (>=)
    docs = [doc(1, "Fed holds rates steady", 0), doc(2, "Fed holds rates steady Wednesday", 2)]
    assert find_near_duplicates(docs) == {2: 1}


def test_jaccard_just_under_threshold_is_not_merged():
    # tokens(1) = floods displace thousands across northern nigeria tuesday (7)
    # tokens(2) = the same seven + rescuers evacuate (9); 7 / 9 = 0.778 < 0.8
    docs = [doc(1, "Floods displace thousands across northern Nigeria Tuesday", 0),
            doc(2, "Floods displace thousands across northern Nigeria Tuesday rescuers evacuate", 1)]
    assert find_near_duplicates(docs) == {}


def test_same_title_more_than_48_hours_apart_is_not_merged():
    t = "Central bank holds interest rates steady"
    assert find_near_duplicates([doc(1, t, 0), doc(2, t, 49)]) == {}


def test_same_title_inside_48_hours_is_merged_and_exactly_48_hours_counts_as_inside():
    t = "Central bank holds interest rates steady"
    assert find_near_duplicates([doc(1, t, 0), doc(2, t, 47)]) == {2: 1}
    assert find_near_duplicates([doc(1, t, 0), doc(2, t, 48)]) == {2: 1}


def test_earlier_document_is_the_target_regardless_of_input_order():
    t = "Central bank holds interest rates steady"
    docs = [doc(9, t, 5), doc(4, t, 1)]  # list order is newest first
    assert find_near_duplicates(docs) == {9: 4}


def test_later_copies_point_at_the_earliest_original_not_at_each_other():
    t = "Central bank holds interest rates steady"
    docs = [doc(1, t, 0), doc(2, t, 10), doc(3, t, 20)]
    assert find_near_duplicates(docs) == {2: 1, 3: 1}


def test_unrelated_titles_are_left_alone():
    docs = [doc(1, "Earthquake strikes coastal Peru overnight", 0),
            doc(2, "Tennis champion announces retirement after final", 1)]
    assert find_near_duplicates(docs) == {}


def test_titles_with_fewer_than_three_tokens_are_never_matched():
    # documented guard: a bare domain name or one-word title carries too little signal
    docs = [doc(1, "Reuters", 0), doc(2, "Reuters", 1), doc(3, "Breaking news", 1), doc(4, "Breaking news", 2)]
    assert find_near_duplicates(docs) == {}


def test_stopwords_and_punctuation_do_not_affect_similarity():
    # both reduce to tokens: central bank holds interest rates steady
    docs = [doc(1, "The Central Bank holds interest rates steady", 0),
            doc(2, "Central bank: holds interest rates -- steady!", 1)]
    assert find_near_duplicates(docs) == {2: 1}


@pytest.mark.parametrize("shuffle", [False, True])
def test_result_is_independent_of_input_order(shuffle):
    docs = [doc(1, "Earthquake strikes coastal Peru overnight", 0),
            doc(2, "Earthquake strikes coastal Peru overnight reports", 1),
            doc(3, "Tennis champion announces retirement after final", 2),
            doc(4, "Tennis champion announces retirement after final match", 3)]
    if shuffle:
        docs = [docs[2], docs[0], docs[3], docs[1]]
    assert find_near_duplicates(docs) == {2: 1, 4: 3}
