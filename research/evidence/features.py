"""Economic measurements for one issuer, calculated independently of future returns.

The caller supplies a point-in-time snapshot with matching fiscal periods,
currencies, units and accounting bases. Flows are trailing twelve months.
Balances are at period end, prior_ is one year earlier and prior2_ two years
earlier. EPS compares a single reporting period with a frozen expectation.
Guidance compares midpoints for the same future period and metric.
Missing inputs invalidate only the affected measurements.
"""

from __future__ import annotations

import math
import re
from datetime import date
from unicodedata import normalize


def _number(value):
    if type(value) not in (int, float):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def _shift(current, previous):
    """Calendar days, positive for a later scheduled date. Require YYYY-MM-DD."""
    if not all(isinstance(d, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in (current, previous)):
        return None
    try:
        return float((date.fromisoformat(current) - date.fromisoformat(previous)).days)
    except ValueError:
        return None


def _risk_change(current, previous):
    """Jaccard distance of word pairs in matched risk passages, without sentiment."""

    def pairs(text):
        if not isinstance(text, str):
            return set()
        words = re.findall(r"\w+", normalize("NFKC", text).casefold())
        return set(zip(words, words[1:], strict=False))

    a, b = pairs(current), pairs(previous)
    if a and b:
        return 1 - len(a & b) / len(a | b)
    return None


def _implied_growth(fcff, ev, rate, terminal, shock):
    """Solve for constant five-year annual growth in free cash flow to the firm.

    End-of-year flows, fixed WACC, Gordon terminal value after year five.
    Rates and growth are decimals. Return None outside the model's search
    interval (-100%, +1000%] rather than clipping to an endpoint.
    """
    if None in (fcff, ev, rate, terminal) or min(fcff, ev, rate) <= 0:
        return None
    lower_rate = min(rate, rate + shock)
    if lower_rate <= 0 or not -1 < terminal < lower_rate or math.isclose(terminal, lower_rate):
        return None
    rate += shock
    target = ev / fcff
    terminal_multiple = (1 + terminal) / (rate - terminal)

    def multiple(growth):
        ratio = (1 + growth) / (1 + rate)
        return sum(ratio**year for year in range(1, 6)) + ratio**5 * terminal_multiple

    lo, hi = -1.0, 10.0
    if not 0 < target <= multiple(hi) or not math.isfinite(multiple(hi)):
        return None
    for _ in range(64):
        mid = (lo + hi) / 2
        if multiple(mid) < target:
            lo = mid
        else:
            hi = mid
    return hi if math.isclose(multiple(hi), target, rel_tol=1e-9) else None


def compute(fields: dict) -> dict[str, float | None]:
    """Return flat features. No missing value is interpreted as zero or neutral."""

    def numbers(*keys):
        return [_number(fields.get(k)) for k in keys]

    out = {}
    for name, current, prior in (
        ("eps_surprise", "eps_actual", "eps_expected"),
        ("guidance_revision", "guidance", "prior_guidance"),
    ):
        a, b = numbers(current, prior)
        delta = a - b if None not in (a, b) else None
        out[name] = delta
        out[name + "_pct"] = delta / abs(b) * 100 if delta is not None and b else None

    # Positive when operating cash exceeds earnings (the negative accrual ratio).
    cfo, income, assets, old = numbers("cfo", "net_income", "assets", "prior_assets")
    out["cash_quality"] = None
    if None not in (cfo, income, assets, old) and min(assets, old) > 0:
        out["cash_quality"] = (cfo - income) / (old + (assets - old) / 2)

    sales, past_sales = numbers("revenue", "prior_revenue")
    for item, flow, days in (
        ("inventory", "cogs", "inventory_days_change"),
        ("receivables", "revenue", "collection_days_change"),
    ):
        balance, past, earlier = numbers(item, "prior_" + item, "prior2_" + item)
        now_flow, old_flow = numbers(flow, "prior_" + flow)
        gap = item + "_gap_pp"
        out[gap] = out[days] = None
        if None in (balance, past) or min(balance, past) < 0:
            continue
        if past > 0 and None not in (sales, past_sales) and min(sales, past_sales) > 0:
            out[gap] = 100 * (balance / past - sales / past_sales)
        if None not in (earlier, now_flow, old_flow) and earlier >= 0 and min(now_flow, old_flow) > 0:
            out[days] = 365 / 2 * ((balance + past) / now_flow - (past + earlier) / old_flow)

    out["risk_change"] = _risk_change(fields.get("risk_text"), fields.get("prior_risk_text"))
    scheduled = fields.get("report_date")
    out["report_shift_days"] = _shift(scheduled, fields.get("expected_report_date"))
    out["reschedule_days"] = _shift(scheduled, fields.get("prior_report_date"))
    fcff, ev, rate, terminal = numbers("fcff", "enterprise_value", "discount_rate", "terminal_growth")
    for suffix, shock in (("", 0.0), ("_low_rate", -0.01), ("_high_rate", 0.01)):
        out["implied_growth" + suffix] = _implied_growth(fcff, ev, rate, terminal, shock)
    return {k: _number(v) for k, v in out.items()}
