"""US Treasury average interest rates (FiscalData). Latest Bills, Notes and Bonds under USA."""
from __future__ import annotations

import json

URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/avg_interest_rates"
PARAMS = {"page[size]": "20", "sort": "-record_date"}
WANTED = {
    "Treasury Bills": ("TREASURY.AVG_RATE.BILLS", "Average interest rate, Treasury Bills"),
    "Treasury Notes": ("TREASURY.AVG_RATE.NOTES", "Average interest rate, Treasury Notes"),
    "Treasury Bonds": ("TREASURY.AVG_RATE.BONDS", "Average interest rate, Treasury Bonds"),
}


def parse(payload: dict) -> list[dict]:
    data = payload.get("data") or []
    if not data:
        return []
    latest = max(r["record_date"] for r in data if r.get("record_date"))
    rows = []
    for r in data:
        if r.get("record_date") != latest or r.get("security_desc") not in WANTED:
            continue
        try:
            value = float(r["avg_interest_rate_amt"])
        except (KeyError, TypeError, ValueError):
            continue
        code, name = WANTED[r["security_desc"]]
        rows.append({"country": "USA", "code": code, "name": name, "period": latest,
                     "value": value, "unit": "%", "source_key": "treasury"})
    return rows


def fetch(http) -> list[dict]:
    from .rss import raise_status

    def handler(resp):
        rows = parse(json.loads(resp.content))
        return rows, len(rows)

    status, rows = http.fetch("treasury", URL, params=PARAMS, handler=handler)
    if status != 200:
        raise_status("treasury", status)
    return rows or []
