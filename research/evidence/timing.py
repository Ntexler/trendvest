"""Exploratory realized earnings timing vs four-week price changes, US listings.

Uses the cached earnings labels, not a record of schedules known in advance.
No vintage verification, costs or tradable fills. The universe is retrospective,
and observations can overlap. fetch.prices labels weeks W-FRI and stores the
configured market index as _MARKET. Skip the final potentially partial week.
"""

import csv
import json
from collections import Counter
from datetime import date, timedelta
from math import isfinite
from pathlib import Path
from statistics import mean, median
from zoneinfo import ZoneInfo

from .clock import instant


def _dates(stamps):
    """Classify each NY release day from that day and four earlier releases."""
    ny = ZoneInfo("America/New_York")
    counts = Counter(instant(ts).astimezone(ny).date() for ts in stamps)
    days = sorted(counts)
    for i, day in enumerate(days):
        window = days[max(0, i - 4) : i + 1]
        drift = (day - window[0]).days - 364  # align weekdays with last year
        if (
            len(window) != 5
            or abs(drift) > 28
            or any(counts[d] != 1 or d.weekday() > 4 for d in window)
            or any(not 60 <= (b - a).days <= 120 for a, b in zip(window, window[1:], strict=False))
        ):
            yield day, None
        else:
            yield day, "early" if drift <= -7 else "late" if drift >= 7 else "usual"


def _outcome(day, dates, stock, index):
    # Never use the announcement week itself, even for Monday releases.
    entry = day + timedelta(days=11 - day.weekday())
    exit_day = entry + timedelta(weeks=4)
    if entry not in dates or exit_day not in dates:
        return None
    i, j = dates[entry], dates[exit_day]
    if not all(v is not None and isfinite(v) and v > 0 for v in (stock[i], stock[j], index[i], index[j])):
        return None
    raw = 100 * (stock[j] / stock[i] - 1)
    return raw, raw - 100 * (index[j] / index[i] - 1)


def _summary(rows):
    report = {}
    for group in ("early", "usual", "late"):
        sample = [(cid, raw, excess) for _, cid, bucket, raw, excess in rows if bucket == group]
        result: dict[str, int | float | None] = {
            "events": len(sample),
            "companies": len({s[0] for s in sample}),
        }
        for pos, metric in [(1, "raw_pct"), (2, "excess_pp")]:
            values = [s[pos] for s in sample]
            result["mean_" + metric] = round(mean(values), 3) if values else None
            result["median_" + metric] = round(median(values), 3) if values else None
        report[group] = result
    return report


def audit(research: Path) -> dict:
    folder = research / "supply_chain/data/chips"

    def load(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    earnings = load("earnings.json")
    weekly = load("prices_weekly.json")
    prices = weekly["series"]
    labels = [date.fromisoformat(d) for d in weekly["dates"]]
    if len(labels) < 6 or labels != sorted(set(labels)) or any(d.weekday() != 4 for d in labels):
        raise ValueError("Expected increasing Friday week labels")
    dates = {d: i for i, d in enumerate(labels[:-1])}
    midpoint = labels[(len(labels) - 1) // 2]
    rows: list[tuple[date, str, str, float, float]] = []
    excluded: Counter[str] = Counter()
    with (folder / "companies.csv").open(encoding="utf-8", newline="") as stream:
        for co in csv.DictReader(line for line in stream if not line.startswith("#")):
            if co["tier"] == "control" or "." in co["ticker"]:
                continue
            cid = co["id"]
            if not earnings.get(cid) or cid not in prices:
                excluded["companies_missing_data"] += 1
                continue
            for day, group in _dates(earnings[cid]):
                if not labels[0] <= day <= labels[-2]:
                    continue
                if group is None:
                    excluded["ambiguous_or_short_history"] += 1
                    continue
                changes = _outcome(day, dates, prices[cid], prices["_MARKET"])
                if changes is None:
                    excluded["missing_or_incomplete_window"] += 1
                    continue
                rows.append((day, cid, group, changes[0], changes[1]))
    return {
        "status": "exploratory_realized_dates",
        "benchmark": load("market.json")["index_ticker"],
        "events": len(rows),
        "excluded": dict(excluded),
        "all": _summary(rows),
        "split_by_release_date": midpoint.isoformat(),
        "before": _summary([r for r in rows if r[0] < midpoint]),
        "on_or_after": _summary([r for r in rows if r[0] >= midpoint]),
    }
