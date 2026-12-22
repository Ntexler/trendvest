"""Monthly revenue in TWD. Chronological by period, not by publication vintage."""

import json
from datetime import date
from math import isfinite
from pathlib import Path
from statistics import mean


def _index(key):
    month = date.fromisoformat(key + "-01")
    if month.isoformat()[:7] != key:
        raise ValueError("expected YYYY-MM")
    return month.year * 12 + month.month - 1


def _month(i):
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def _forecast(series, t):
    # Exact calendar lags. Never shift observations across a missing month.
    if any(series.get(t - lag) is None for lag in (1, 2, 3, 12, 13, 14, 15)):
        return None
    recent = sum(series[t - k] for k in (1, 2, 3))
    prior = sum(series[t - k] for k in (13, 14, 15))
    seasonal = series[t - 12] * recent / prior
    last = series[t - 1]
    return {"last": last, "seasonal": seasonal, "blend": (last + seasonal) / 2}


def _scores(errors):
    return {
        "matched": len(errors),
        "mape_pct": {
            name: round(mean(row[name] for row in errors), 4) if errors else None
            for name in ("last", "seasonal", "blend")
        },
    }


def evaluate(monthly):
    """Equal weight per issuer-month. All models use the same scorable targets."""
    panel, issuers = [], {}
    for issuer, data in sorted(monthly.items()):
        series = {
            _index(k): v if type(v) in (int, float) and isfinite(v) and v > 0 else None
            for k, v in data.get("series", {}).items()
        }
        errors = []
        targets = range(min(series) + 15, max(series) + 1) if series else ()
        for t in targets:
            forecast = _forecast(series, t)
            if forecast and series.get(t) is not None:
                errors.append({name: 100 * abs(value / series[t] - 1) for name, value in forecast.items()})
        panel.extend(errors)
        end = max(series) if series else None
        issuers[issuer] = {
            **_scores(errors),
            "possible": len(targets),
            "latest_period": _month(end) if end is not None else None,
            "target_period": _month(end + 1) if end is not None else None,
            "forecast_twd": _forecast(series, end + 1) if end is not None else None,
        }
    return {
        **_scores(panel),
        "possible": sum(row["possible"] for row in issuers.values()),
        "issuers": issuers,
        "limitations": [
            "Snapshot only. Publication times and revision vintages unavailable.",
            "Revenue only. No inference about stock prices or returns.",
        ],
    }


def audit(research: Path) -> dict:
    path = research / "supply_chain/data/chips/pulses.json"
    return evaluate(json.loads(path.read_text(encoding="utf-8"))["monthly"])
