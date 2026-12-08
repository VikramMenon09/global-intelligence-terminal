"""ECB EUR/USD reference rate (CSV). Stored under the pseudo-country EMU."""
from __future__ import annotations

import csv
import io

URL = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A"
PARAMS = {"lastNObservations": "5", "format": "csvdata"}


def parse(text: str) -> list[dict]:
    rows = []
    for rec in csv.DictReader(io.StringIO(text)):
        period, val = rec.get("TIME_PERIOD"), rec.get("OBS_VALUE")
        if not period or val in (None, ""):
            continue
        rows.append({"country": "EMU", "code": "ECB.EXR.USD.EUR", "name": "EUR/USD reference rate (ECB)",
                     "period": period, "value": float(val), "unit": "USD per EUR", "source_key": "ecb_fx"})
    return rows


def fetch(http) -> list[dict]:
    from .rss import raise_status

    def handler(resp):
        rows = parse(resp.text)
        return rows, len(rows)

    status, rows = http.fetch("ecb_fx", URL, params=PARAMS, handler=handler)
    if status != 200:
        raise_status("ecb_fx", status)
    return rows or []
