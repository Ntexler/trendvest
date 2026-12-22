"""Offline Twin diagnostics and a separate paired replay. No live writes or downloads."""

from __future__ import annotations

import csv
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import timedelta
from math import isfinite
from pathlib import Path
from statistics import mean

from .clock import instant, sessions_us

ASIA = set("T KS KQ TW TWO HK SS SZ NS JK AX".split())  # same universe as peer_leadlag


def _memberships(research):
    for path in sorted((research / "supply_chain/data").glob("*/companies.csv")):
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(line for line in f if not line.startswith("#")):
                if row["tier"] != "control":
                    yield row["ticker"], path.parent.name + ":" + row["segment"]


def _pairs(memberships):
    by_segment = defaultdict(set)
    for ticker, segment in memberships:
        by_segment[segment].add(ticker)
    result = defaultdict(list)
    for segment in sorted(by_segment):
        group = by_segment[segment]
        leaders = sorted(t for t in group if t.rpartition(".")[2] in ASIA and "." in t)
        followers = sorted(t for t in group if "." not in t)
        for a in leaders:
            for b in followers:
                result[a, b].append(segment)
    return dict(sorted(result.items()))


def pair_segments(research: Path) -> dict:
    """Unique Asia/US pairs with all matching segments, as of the supplied snapshot."""
    return _pairs(_memberships(research))


def _summary(rows):
    def pct(key):
        return round(100 * mean(key(r) for r in rows), 4) if rows else None

    return {
        "n": len(rows),
        "entry_dates": len({r["entry"] for r in rows}),
        "raw_pct": pct(lambda r: float(r["ret"])),
        "after_cost_pct": pct(lambda r: float(r["ret"]) - float(r["excess"]) + float(r["net"])),
        "net_excess_pct": pct(lambda r: float(r["net"])),
    }


def audit(research: Path) -> dict:
    """Describe the frozen v1 ledger. Disjointness is by ticker/holding interval only."""
    memberships = list(_memberships(research))
    with (research / "twin_live/ledger.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    experiment = [r for r in rows if r["arm"] == "experiment"]
    controls = [r for r in rows if r["arm"] == "control"]
    disjoint = [
        c
        for c in controls
        if not any(
            c["twin_t"] == e["twin_t"] and c["entry"] <= e["exit"] and e["entry"] <= c["exit"]
            for e in experiment
        )
    ]
    keys = {(e["twin_t"], e["entry"], e["exit"]) for e in experiment}
    return {
        "memberships": len(memberships),
        "tickers": len(dict(memberships)),
        "asia_us_pairs_first_membership": len(_pairs(dict(reversed(memberships)).items())),
        "asia_us_pairs_all_memberships": len(_pairs(memberships)),
        "experiment": _summary(experiment),
        "all_controls": _summary(controls),
        "same_position_controls": sum((r["twin_t"], r["entry"], r["exit"]) in keys for r in controls),
        "nonoverlapping_controls": _summary(disjoint),
        "nonoverlapping_us_controls": _summary([r for r in disjoint if "." not in r["twin_t"]]),
        "limitations": [
            "Snapshot membership is not historical point-in-time membership.",
            "Ledger means are per closed trade. Disjoint controls are not matched or independent.",
            "No timestamped post-open executable quotes in the ledger. No v2 performance inferred.",
        ],
    }


def _positive(value):
    return type(value) in (float, int) and isfinite(value) and value > 0


def replay(signals, sessions, *, pairs, universe_at, round_trip_bps, capital=60000, stake=10000, hold=10):
    """Paired paper experiment. Input must match the XNYS calendar.

    signals: leader, twin, z (computed with prior history), closed_at, observed_at.
    sessions: open_at, close_at, quotes keyed by ticker. Include the preceding session.
    Quotes: open (known at open_at), ask_at, ask (first executable ask 1–5 minutes
    after open), close (scheduled closing fill). Use aligned USD prices. All times
    need a UTC offset. Supply pair_segments(research) and its true snapshot time.

    Both arms reserve the same opportunities. On a gap up the filtered arm holds
    cash. Fractional shares, fixed fee on notional prepaid, no interest or taxes
    beyond the supplied cost. Missing exits block settlement, never skip ahead.
    """
    if type(hold) is not int or hold < 1 or not _positive(capital) or not _positive(stake):
        raise ValueError("invalid hold, capital or stake")
    if not _positive(round_trip_bps) or round_trip_bps >= 10000:
        raise ValueError("specify positive round-trip costs in basis points")
    universe_at = instant(universe_at)
    sessions = list(sessions)
    opens, closes = sessions_us(sessions)
    reasons: Counter[str] = Counter()
    candidates: dict[int, dict[str, tuple[float, str]]] = defaultdict(dict)
    for signal in signals:
        a, b, z = signal["leader"], signal["twin"], signal["z"]
        event = instant(signal["closed_at"])
        observed = instant(signal["observed_at"])
        i = bisect_right(opens, event)
        if (a, b) not in pairs or not _positive(z) or z <= 2:
            reasons["not_eligible"] += 1
        elif i == 0 or i == len(opens) or not (closes[i - 1] < event <= observed < opens[i]):
            reasons["missing_window_or_late_signal"] += 1
        elif universe_at > event:
            reasons["future_universe"] += 1
        else:
            if b in candidates[i]:
                reasons["duplicate_twin"] += 1
            candidates[i][b] = min(candidates[i].get(b, (-z, a)), (-z, a))

    cash = {"no_filter": capital, "gap": capital}
    reserved = stake * (1 + round_trip_bps / 10000)
    positions, trades = {}, []
    for i, session in enumerate(sessions):
        quotes = session.get("quotes", {})
        orders = []
        for b, (minus_z, a) in candidates[i].items():
            quote = quotes.get(b, {})
            prev = sessions[i - 1].get("quotes", {}).get(b, {}).get("close")
            if not all(map(_positive, (prev, quote.get("open"), quote.get("ask")))) or not quote.get(
                "ask_at"
            ):
                reasons["missing_quote"] += 1
                continue
            fill = instant(quote["ask_at"])
            lag = fill - opens[i]
            if not timedelta(minutes=1) <= lag <= timedelta(minutes=5) or fill >= closes[i]:
                reasons["invalid_fill_time"] += 1
                continue
            orders.append((fill, minus_z, b, a, quote["ask"], quote["open"] <= prev))
        for fill, minus_z, b, a, price, gap_pass in sorted(orders):
            if b in positions or min(cash.values()) < reserved:
                reasons["holding" if b in positions else "capital"] += 1
                continue
            cash["no_filter"] -= reserved
            if gap_pass:
                cash["gap"] -= reserved
            trade = {
                "leader": a,
                "twin": b,
                "z": -minus_z,
                "entered_at": fill.isoformat(),
                "ask": price,
                "gap_pass": gap_pass,
                "status": "pending",
            }
            positions[b] = (i + hold - 1, trade)
            trades.append(trade)
        # A position due at this close still occupies its slot during this open.
        for b, (due, trade) in list(positions.items()):
            if due != i:
                continue
            exit_price = quotes.get(b, {}).get("close")
            if not _positive(exit_price):
                reasons["missing_exit"] += 1
                trade["status"] = "unpriced"
                continue
            proceeds = stake * exit_price / trade["ask"]
            cash["no_filter"] += proceeds
            if trade["gap_pass"]:
                cash["gap"] += proceeds
            trade.update(
                status="closed",
                exited_at=closes[i].isoformat(),
                close=exit_price,
                no_filter_usd=proceeds - reserved,
                gap_usd=proceeds - reserved if trade["gap_pass"] else 0,
            )
            del positions[b]

    return {
        "id": "twin-shadow-v2",
        "mode": "offline_paired",
        "trades": trades,
        "reasons": dict(sorted(reasons.items())),
        "unsettled": len(positions),
        "net_pnl_usd": None if positions or not trades else {k: v - capital for k, v in cash.items()},
    }
