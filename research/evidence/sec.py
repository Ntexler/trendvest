"""Turn a local SEC Companyfacts document into annual USD inputs for features.compute.

No fetch, inference of release time, or stitching across filings. The caller
must provide the accession's publication and observation times separately.
"""

import re
from datetime import date, timedelta

from .features import _number

FLOWS = {
    "cfo": ("NetCashProvidedByUsedInOperatingActivities",),
    "net_income": ("NetIncomeLoss",),
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"),
    "cogs": ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"),
}
BALANCES = {
    "assets": ("Assets",),
    "inventory": ("InventoryNet",),
    "receivables": ("AccountsReceivableNetCurrent",),
}
YEAR_DAYS = (364, 365, 366, 371)  # 52/53 weeks or a calendar year


def _day(text):
    if not isinstance(text, str) or date.fromisoformat(text).isoformat() != text:
        raise ValueError("Expected YYYY-MM-DD")
    return date.fromisoformat(text)


def _observations(gaap, tags, accession):
    for tag in tags:
        for unit, rows in gaap.get(tag, {}).get("units", {}).items():
            for row in rows:
                if row.get("accn") == accession:
                    if row.get("form") != "10-K" or row.get("fp") != "FY":
                        raise ValueError("Expected annual 10-K only")
                    yield tag, unit, row


def annual(companyfacts: dict, *, cik: int, accession: str, period_end: str, prior_end: str) -> dict:
    """Require annual cash flow, earnings and both assets. Optional pairs share one tag."""
    issuer = str(companyfacts.get("cik"))
    if type(cik) is not int or cik <= 0 or not re.fullmatch(r"[0-9]{1,10}", issuer) or int(issuer) != cik:
        raise ValueError("CIK mismatch")
    # SEC accession prefixes may identify a filing agent instead of the issuer.
    if not isinstance(accession, str) or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession):
        raise ValueError("Invalid accession")
    current, prior = _day(period_end), _day(prior_end)
    if (current - prior).days not in YEAR_DAYS:
        raise ValueError("Expected consecutive year ends")
    gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    starts = {current: prior + timedelta(days=1)}
    out = {}
    for field, tags in {**FLOWS, **BALANCES}.items():
        values: dict[date, float] = {}
        concepts: dict[date, set[str]] = {}
        for tag, unit, row in _observations(gaap, tags, accession):
            end = _day(row.get("end"))
            start = None
            if field in FLOWS:
                start = _day(row.get("start"))
                if (end - start).days + 1 not in YEAR_DAYS:
                    continue  # quarterly and YTD figures embedded in the 10-K
            elif "start" in row:
                continue
            if end > current:
                raise ValueError("Requested period precedes the filing's latest period")
            if end not in (current, prior):
                continue
            if start and starts.setdefault(end, start) != start:
                raise ValueError("Conflicting annual periods")
            value = row.get("val")
            if unit != "USD" or _number(value) is None or values.setdefault(end, value) != value:
                raise ValueError(f"Invalid or conflicting USD facts for {field}")
            concepts.setdefault(end, set()).add(tag)
        if field in ("cfo", "net_income"):
            if current not in values:
                raise ValueError(f"Missing annual {field}")
            out[field] = values[current]
        elif len(values) == 2 and concepts[current] & concepts[prior]:
            out[field], out["prior_" + field] = values[current], values[prior]
        elif field == "assets":
            raise ValueError("Missing year-end assets or comparative")
    return out
