"""Optional descriptors of one externally time-gated issuer snapshot.

Each analyst contributes its latest signed revision for the same metric, horizon
and window. Count distinct nonroutine open-market buyers over the prior 30 days.
Short interest is outstanding shares, not daily short volume. Use matching
trailing average daily volumes (ADV) for the two publication dates.

Revenue and net government obligations (including cancellations) cover the same
year. Redemption exposure is the nonnegative value attributable to this issuer,
not whole-fund flows. Use matching currencies for each ratio. Opening book sizes
are contemporaneous and in the same units. Interest is a full-year static
scenario assuming immediate repricing. These measurements are not forecasts.
"""

from math import isfinite

FIELDS = {
    "analyst_up",
    "analyst_down",
    "nonroutine_buyers_30d",
    "short_interest_shares",
    "adv_shares",
    "prior_short_interest_shares",
    "prior_adv_shares",
    "government_net_obligations",
    "revenue",
    "fund_redemption_exposure",
    "adv_value",
    "opening_bid_size",
    "opening_ask_size",
    "rate_shock_bps",
    "unhedged_floating_debt",
}


def _number(x):
    if type(x) in (float, int):
        try:
            if isfinite(x):
                return float(x)
        except OverflowError:
            pass
    return None


def measure(fields: dict) -> dict[str, float | None]:
    """Return independent measurements. Missing data never imply zero."""
    values = {key: _number(fields.get(key)) for key in FIELDS}
    for key, v in values.items():
        if v is None:
            continue
        if v < 0 and key not in ("government_net_obligations", "rate_shock_bps"):
            values[key] = None
        if key in ("analyst_up", "analyst_down", "nonroutine_buyers_30d") and not v.is_integer():
            values[key] = None

    def ratio(num, den):
        a, b = values[num], values[den]
        return _number(a / b) if a is not None and b else None

    def balance(left, right):
        a, b = values[left], values[right]
        if None in (a, b) or not 0 < a + b < float("inf"):
            return None
        return (a - b) / (a + b)

    analyst = balance("analyst_up", "analyst_down")
    current = ratio("short_interest_shares", "adv_shares")
    prior = ratio("prior_short_interest_shares", "prior_adv_shares")
    debt = ratio("unhedged_floating_debt", "revenue")
    shock = values["rate_shock_bps"]
    return {
        "analyst_disagreement": 1 - abs(analyst) if analyst is not None else None,
        "days_to_cover_change": current - prior if None not in (current, prior) else None,
        "insider_buyers_30d": values["nonroutine_buyers_30d"],
        "obligations_to_revenue": ratio("government_net_obligations", "revenue"),
        "redemption_days": ratio("fund_redemption_exposure", "adv_value"),
        "opening_imbalance": balance("opening_bid_size", "opening_ask_size"),
        "interest_cost_to_revenue": _number(debt * (shock / 10000)) if None not in (debt, shock) else None,
    }
