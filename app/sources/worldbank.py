"""World Bank indicators (most recent non-empty value per country, `mrnev=1`)."""
from __future__ import annotations

import json

from ..detect.countries import ISO3_INFO

BASE = "https://api.worldbank.org/v2/country/all/indicator/{code}"
PARAMS = {"format": "json", "per_page": "20000", "mrnev": "1"}
INDICATORS = [
    ("NY.GDP.MKTP.KD.ZG", "GDP growth (annual %)", "%"),
    ("FP.CPI.TOTL.ZG", "Inflation, consumer prices (annual %)", "%"),
    ("SL.UEM.TOTL.ZS", "Unemployment (% of labour force)", "%"),
]


def parse(payload, code: str, name: str, unit: str) -> tuple[list[dict], int]:
    """Returns (rows, skipped). Aggregates (regions, income groups) and null values are skipped."""
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        raise ValueError("unexpected World Bank payload shape")
    rows, skipped = [], 0
    for r in payload[1]:
        iso3 = (r.get("countryiso3code") or "").upper()
        value = r.get("value")
        if iso3 not in ISO3_INFO or value is None or not r.get("date"):
            skipped += 1
            continue
        rows.append({"country": iso3, "code": code, "name": name, "period": str(r["date"]),
                     "value": float(value), "unit": unit, "source_key": "worldbank"})
    return rows, skipped


def fetch(http) -> list[dict]:
    from .rss import raise_status

    out: list[dict] = []
    for code, name, unit in INDICATORS:
        def handler(resp, code=code, name=name, unit=unit):
            rows, _ = parse(json.loads(resp.content), code, name, unit)
            return rows, len(rows)

        status, rows = http.fetch("worldbank", BASE.format(code=code), params=PARAMS, handler=handler)
        if status != 200:
            raise_status("worldbank", status)
        out.extend(rows or [])
    return out
