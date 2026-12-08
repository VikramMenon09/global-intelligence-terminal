"""Robust z-scores, anomaly rules and the event score (ARCHITECTURE.md section 4)."""
from __future__ import annotations

import math

import pytest

from app.detect import anomaly
from app.detect.anomaly import evaluate_series, mad, median, recency, score_event, tone_z, volume_z

# 24 hourly counts: eight 7s, eight 10s, eight 13s.
#   sorted: positions 11 and 12 (0-based) are both 10            -> median = 10
#   |x - 10| = 3 (16 times), 0 (8 times); sorted positions 11,12 are both 3 -> MAD = 3
#   1.4826 * 3 = 4.4478 > sqrt(10) = 3.1623                        -> the MAD term is the scale
SPREAD = [7] * 8 + [10] * 8 + [13] * 8


def test_median_even_odd_and_unsorted():
    assert median([3, 1, 2]) == 2.0
    assert median([4, 1, 3, 2]) == 2.5          # (2 + 3) / 2
    assert median([5]) == 5.0


def test_median_of_empty_raises():
    with pytest.raises(ValueError):
        median([])


def test_mad_ignores_a_single_outlier():
    # median([1,2,3,4,100]) = 3; |x-3| = 2,1,0,1,97 -> sorted 0,1,1,2,97 -> median 1
    assert mad([1, 2, 3, 4, 100]) == 1.0


def test_volume_z_with_mad_scale():
    z, med, scale = volume_z(26, SPREAD)
    assert med == 10.0
    assert scale == pytest.approx(4.4478)       # 1.4826 * 3
    assert z == pytest.approx(3.59728, abs=1e-4)  # (26 - 10) / 4.4478 = 16 / 4.4478


def test_volume_z_with_sqrt_floor_scale_all_zero_baseline():
    # median 0, MAD 0 -> scale = max(0, sqrt(max(0, 1))) = 1 ; z = (8 - 0) / 1 = 8
    z, med, scale = volume_z(8, [0] * 24)
    assert (z, med, scale) == (8.0, 0.0, 1.0)


def test_volume_z_with_sqrt_floor_scale_constant_baseline():
    # median 16, MAD 0 -> scale = sqrt(16) = 4 ; z = (30 - 16) / 4 = 3.5
    z, med, scale = volume_z(30, [16] * 24)
    assert (z, med, scale) == (3.5, 16.0, 4.0)


def test_volume_z_is_negative_below_the_median():
    z, _, _ = volume_z(4, [16] * 24)            # (4 - 16) / 4
    assert z == -3.0


def test_tone_z_uses_mad_scale_when_it_exceeds_the_floor():
    # tones: eight -3, eight -2, eight -1 -> median -2, MAD 1 -> scale 1.4826
    # z = (-6 - -2) / 1.4826 = -2.6980
    z, med, scale = tone_z(-6.0, [-3.0] * 8 + [-2.0] * 8 + [-1.0] * 8)
    assert med == -2.0
    assert scale == pytest.approx(1.4826)
    assert z == pytest.approx(-2.69798, abs=1e-4)


def test_tone_scale_floor_is_half_a_point_when_mad_is_zero():
    # all tones -2.0: MAD 0 -> scale max(0, 0.5) = 0.5 ; z = (-5 - -2) / 0.5 = -6
    z, _, scale = tone_z(-5.0, [-2.0] * 24)
    assert scale == 0.5
    assert z == -6.0


def test_tone_scale_floor_beats_a_small_mad():
    # tones eight -2.2, eight -2.0, eight -1.8 -> median -2.0, MAD 0.2 -> 1.4826*0.2 = 0.2965 < 0.5
    z, med, scale = tone_z(-4.0, [-2.2] * 8 + [-2.0] * 8 + [-1.8] * 8)
    assert scale == 0.5
    assert z == pytest.approx(-4.0)             # (-4 - -2) / 0.5


# ---------------------------------------------------------------- when an anomaly is raised

FLAT10 = [10.0] * 24                            # median 10, MAD 0 -> scale sqrt(10) = 3.1623
FLAT_TONE = [-2.0] * 24


def ev(observed=40, tone=-2.0, counts=None, tones=None, domains=4, **kw):
    return evaluate_series(observed, tone, FLAT10 if counts is None else counts,
                           FLAT_TONE if tones is None else tones, n_domains=domains, **kw)


def test_volume_anomaly_is_raised_with_the_hand_computed_z():
    r = ev(observed=40)                         # (40 - 10) / sqrt(10) = 9.4868
    assert r["is_anomaly"] is True
    assert r["reason"] == "volume"
    assert r["volume_z"] == pytest.approx(9.48683, abs=1e-4)
    assert r["baseline_median"] == 10.0
    assert r["baseline_n"] == 24
    assert r["tone_z"] == 0.0


def test_all_zero_baseline_with_eight_articles_gives_z_eight_and_is_raised():
    r = evaluate_series(8, -2.0, [0.0] * 24, FLAT_TONE, n_domains=3)
    assert r["volume_z"] == 8.0
    assert r["is_anomaly"] is True


def test_not_raised_when_baseline_has_fewer_than_24_hours():
    r = ev(observed=500, counts=[10.0] * 23)
    assert r["is_anomaly"] is False
    assert r["reason"] == "baseline_too_short"
    assert r["volume_z"] is None


def test_raised_with_exactly_24_baseline_hours():
    assert ev(observed=40, counts=[10.0] * 24)["is_anomaly"] is True


def test_not_raised_when_fewer_than_five_articles_even_if_z_is_huge():
    r = evaluate_series(4, -2.0, [0.0] * 24, FLAT_TONE, n_domains=9)   # z = 4 >= 3.5 but only 4 articles
    assert r["volume_z"] == 4.0
    assert r["is_anomaly"] is False
    assert r["reason"] == "below_min_articles"


def test_raised_at_exactly_five_articles_and_three_domains():
    r = evaluate_series(5, -2.0, [0.0] * 24, FLAT_TONE, n_domains=3)   # z = 5, boundaries inclusive
    assert r["is_anomaly"] is True


def test_not_raised_with_fewer_than_three_domains():
    r = ev(observed=40, domains=2)
    assert r["is_anomaly"] is False
    assert r["reason"] == "too_few_domains"


def test_not_raised_when_the_domain_count_is_unknown():
    r = evaluate_series(40, -2.0, FLAT10, FLAT_TONE, n_domains=None)
    assert r["is_anomaly"] is False


def test_not_raised_below_the_z_threshold():
    # median 16, scale 4: 28 -> z = 3.0 < 3.5
    r = evaluate_series(28, -2.0, [16.0] * 24, FLAT_TONE, n_domains=5)
    assert r["volume_z"] == 3.0
    assert r["is_anomaly"] is False


def test_raised_when_z_equals_the_threshold_exactly():
    r = evaluate_series(30, -2.0, [16.0] * 24, FLAT_TONE, n_domains=5)  # z = 14 / 4 = 3.5
    assert r["volume_z"] == 3.5
    assert r["is_anomaly"] is True


def test_custom_threshold_and_minimums_are_honoured():
    r = evaluate_series(28, -2.0, [16.0] * 24, FLAT_TONE, z_threshold=3.0, n_domains=5)
    assert r["is_anomaly"] is True
    r = evaluate_series(40, -2.0, [10.0] * 10, FLAT_TONE, min_baseline_hours=10, n_domains=4)
    assert r["is_anomaly"] is True
    r = evaluate_series(40, -2.0, FLAT10, FLAT_TONE, min_articles=50, n_domains=4)
    assert r["is_anomaly"] is False
    r = evaluate_series(40, -2.0, FLAT10, FLAT_TONE, min_domains=5, n_domains=4)
    assert r["is_anomaly"] is False


def test_raised_on_tone_alone_when_volume_is_normal():
    # volume flat: observed 10 vs median 10 -> z = 0
    # tones: eight -2.2, eight -2.0, eight -1.8 -> median -2.0, scale floor 0.5
    # observed tone -4.0 -> tone_z = (-4.0 + 2.0) / 0.5 = -4.0 <= -3.5
    tones = [-2.2] * 8 + [-2.0] * 8 + [-1.8] * 8
    r = evaluate_series(10, -4.0, FLAT10, tones, n_domains=4)
    assert r["volume_z"] == 0.0
    assert r["tone_z"] == pytest.approx(-4.0)
    assert r["is_anomaly"] is True
    assert r["reason"] == "tone"


def test_tone_alone_still_needs_the_volume_minimums():
    tones = [-2.2] * 8 + [-2.0] * 8 + [-1.8] * 8
    assert evaluate_series(4, -4.0, FLAT10, tones, n_domains=4)["is_anomaly"] is False   # < 5 articles
    assert evaluate_series(10, -4.0, FLAT10, tones, n_domains=2)["is_anomaly"] is False  # < 3 domains
    assert evaluate_series(10, -4.0, [10.0] * 23, tones, n_domains=4)["is_anomaly"] is False  # short baseline


def test_a_positive_tone_swing_is_not_an_anomaly():
    tones = [-2.2] * 8 + [-2.0] * 8 + [-1.8] * 8
    r = evaluate_series(10, 0.0, FLAT10, tones, n_domains=4)    # tone_z = +4.0
    assert r["tone_z"] == pytest.approx(4.0)
    assert r["is_anomaly"] is False


def test_tone_z_is_none_without_a_tone_baseline():
    r = evaluate_series(40, -2.0, FLAT10, [], n_domains=4)
    assert r["tone_z"] is None
    assert r["is_anomaly"] is True               # volume still triggers


# ---------------------------------------------------------------------------- score

def test_recency_halves_every_24_hours():
    assert recency(0) == 0.5
    assert recency(24) == 0.25
    assert recency(48) == 0.125


def test_score_case_one_volume_tone_breadth_recency():
    # volume_z 5.0, tone_z -2.0, 4 domains, age 24 h
    # s = 0.25*5 + 0.15*2 + 0.2*ln(5) + 0.5*0.5**1
    #   = 1.25 + 0.30 + 0.2*1.6094379 + 0.25 = 2.1218876
    # score = 100 * (1 - e^-2.1218876) = 100 * (1 - 0.119805) = 88.02
    score, parts = score_event(5.0, -2.0, 4, 24.0)
    assert round(score, 2) == 88.02
    assert parts["volume"] == pytest.approx(1.25)
    assert parts["tone"] == pytest.approx(0.30)
    assert parts["breadth"] == pytest.approx(0.3218876, abs=1e-6)
    assert parts["recency"] == pytest.approx(0.25)


def test_score_case_two_cluster_has_only_breadth_and_recency():
    # no z values, 2 domains, age 0: s = 0.2*ln(3) + 0.5 = 0.2197225 + 0.5 = 0.7197225
    # score = 100 * (1 - e^-0.7197225) = 100 * (1 - 0.486887) = 51.31
    score, parts = score_event(None, None, 2, 0.0)
    assert round(score, 2) == 51.31
    assert parts["volume"] == 0.0 and parts["tone"] == 0.0


def test_score_case_three_fractional_age():
    # volume_z 3.5, tone_z -1.0, 9 domains, age 12 h
    # s = 0.875 + 0.15 + 0.2*ln(10) + 0.5*0.5**0.5 = 0.875 + 0.15 + 0.460517 + 0.353553 = 1.839070
    # score = 100 * (1 - e^-1.839070) = 84.10
    score, _ = score_event(3.5, -1.0, 9, 12.0)
    assert round(score, 2) == 84.10


def test_score_ignores_negative_volume_and_positive_tone():
    # volume_z -3 -> max(-3, 0) = 0 ; tone_z +2 -> max(-2, 0) = 0 ; 1 domain ; age 48 h
    # s = 0.2*ln(2) + 0.5*0.25 = 0.1386294 + 0.125 = 0.2636294 ; score = 100*(1 - e^-0.2636294) = 23.17
    score, parts = score_event(-3.0, 2.0, 1, 48.0)
    assert parts["volume"] == 0.0 and parts["tone"] == 0.0
    assert round(score, 2) == 23.17


def test_score_is_between_zero_and_one_hundred_and_grows_with_volume():
    low, _ = score_event(0.0, 0.0, 1, 1000.0)
    high, _ = score_event(1000.0, -1000.0, 50, 0.0)
    assert 0.0 <= low < high <= 100.0
    assert math.isclose(high, 100.0, abs_tol=1e-9)


def test_constants_match_the_spec():
    assert (anomaly.MIN_BASELINE_HOURS, anomaly.MIN_ARTICLES, anomaly.MIN_DOMAINS) == (24, 5, 3)
    assert anomaly.Z_THRESHOLD == 3.5
    assert anomaly.TONE_SCALE_FLOOR == 0.5
    assert anomaly.QUAD_TOPIC[4] == "material-conflict" and anomaly.QUAD_LABEL[1] == "Verbal cooperation"
