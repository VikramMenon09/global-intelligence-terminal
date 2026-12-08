"""Robust z-score anomaly scoring and event scoring. Pure functions, no I/O.

scale     = max(1.4826 * MAD, sqrt(max(median, 1)))        (volume)
volume_z  = (observed - median) / scale
tone_z    = (observed_tone - median_tone) / max(1.4826 * MAD_tone, 0.5)
`observed` and the baseline are distinct articles (n_urls) per hour (ADR-04-002).
An anomaly needs a baseline of >= MIN_BASELINE_HOURS points, observed >= MIN_ARTICLES,
>= MIN_DOMAINS distinct domains and (volume_z >= z_threshold or tone_z <= -z_threshold).

score = 100 * (1 - exp(-s)),  s = 0.25*max(volume_z,0) + 0.15*max(-tone_z,0)
                                   + 0.2*ln(1 + n_domains) + recency
recency = 0.5 * 0.5 ** (age_hours / 24)
"""
from __future__ import annotations

import math

MIN_BASELINE_HOURS = 24
MIN_ARTICLES = 5
MIN_DOMAINS = 3
Z_THRESHOLD = 3.5
TONE_SCALE_FLOOR = 0.5

QUAD_TOPIC = {
    1: "verbal-cooperation",
    2: "material-cooperation",
    3: "verbal-conflict",
    4: "material-conflict",
}
QUAD_LABEL = {
    1: "Verbal cooperation",
    2: "Material cooperation",
    3: "Verbal conflict",
    4: "Material conflict",
}


def median(values: list[float]) -> float:
    """Standard median (mean of the two middle values for even n). Raises on empty."""
    s = sorted(values)
    n = len(s)
    if n == 0:
        raise ValueError("median of empty sequence")
    mid = n // 2
    return float(s[mid]) if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def mad(values: list[float]) -> float:
    """Median absolute deviation about the median."""
    m = median(values)
    return median([abs(v - m) for v in values])


def volume_z(observed: float, baseline: list[float]) -> tuple[float, float, float]:
    """Returns (z, baseline_median, scale)."""
    med = median(baseline)
    scale = max(1.4826 * mad(baseline), math.sqrt(max(med, 1.0)))
    return (observed - med) / scale, med, scale


def tone_z(observed_tone: float, baseline_tones: list[float]) -> tuple[float, float, float]:
    """Returns (z, baseline_median, scale)."""
    med = median(baseline_tones)
    scale = max(1.4826 * mad(baseline_tones), TONE_SCALE_FLOOR)
    return (observed_tone - med) / scale, med, scale


def evaluate_series(
    observed: int,
    observed_tone: float | None,
    baseline_counts: list[float],
    baseline_tones: list[float],
    z_threshold: float = Z_THRESHOLD,
    min_baseline_hours: int = MIN_BASELINE_HOURS,
    min_articles: int = MIN_ARTICLES,
    n_domains: int | None = None,
    min_domains: int = MIN_DOMAINS,
) -> dict:
    """Evaluate one (country, quad) series for the newest complete hour.

    Returns a dict with volume_z, tone_z (None when the tone baseline is empty),
    baseline_median, tone_median, baseline_n and `is_anomaly`.
    """
    result = {
        "observed": observed,
        "baseline_n": len(baseline_counts),
        "volume_z": None,
        "tone_z": None,
        "baseline_median": None,
        "tone_median": None,
        "is_anomaly": False,
        "n_domains": n_domains,
        "reason": None,
    }
    if len(baseline_counts) < min_baseline_hours:
        result["reason"] = "baseline_too_short"
        return result
    vz, med, _ = volume_z(observed, baseline_counts)
    result["volume_z"], result["baseline_median"] = vz, med
    if observed_tone is not None and baseline_tones:
        tz, tmed, _ = tone_z(observed_tone, baseline_tones)
        result["tone_z"], result["tone_median"] = tz, tmed
    if observed < min_articles:
        result["reason"] = "below_min_articles"
        return result
    if n_domains is None or n_domains < min_domains:
        result["reason"] = "too_few_domains"
        return result
    if vz >= z_threshold:
        result["is_anomaly"], result["reason"] = True, "volume"
    elif (result["tone_z"] is not None and result["tone_z"] <= -z_threshold
          and len(baseline_tones) >= min_baseline_hours):
        result["is_anomaly"], result["reason"] = True, "tone"
    return result


def recency(age_hours: float) -> float:
    return 0.5 * 0.5 ** (max(age_hours, 0.0) / 24.0)


def score_event(vz: float | None, tz: float | None, n_domains: int, age_hours: float) -> tuple[float, dict]:
    """Returns (score 0-100, parts) where parts = {volume, tone, breadth, recency}."""
    volume = 0.25 * max(vz or 0.0, 0.0)
    tone = 0.15 * max(-(tz or 0.0), 0.0)
    breadth = 0.2 * math.log(1 + max(n_domains, 0))
    rec = recency(age_hours)
    s = volume + tone + breadth + rec
    return 100.0 * (1.0 - math.exp(-s)), {
        "volume": volume, "tone": tone, "breadth": breadth, "recency": rec,
    }
