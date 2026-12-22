"""Paired, capacity-constrained US earnings replay. Never writes to the live wallet."""

from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import timedelta
from math import isfinite

from .clock import instant, sessions_us
from .record import freeze


def _price(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _ask(quote, opened):
    if not _price(quote.get("ask")) or not quote.get("ask_at"):
        return None
    lag = instant(quote["ask_at"]) - opened
    return quote["ask"] if lag == timedelta(minutes=1) else None


def _momentum(sessions, i, ticker):
    """Price-only filter, from 252 to 21 sessions before entry. No forward fills."""
    if i < 252:
        return None
    first, last = [sessions[i - lag].get("quotes", {}).get(ticker, {}).get("close") for lag in (252, 21)]
    return last > first if _price(first) and _price(last) else None


def _plan(events, locked, opens, closes, mode):
    """Select using event info only. Matching is supplied before the result."""
    planned = defaultdict(list)
    excluded: Counter[str] = Counter()
    seen = set()
    for event in events:
        card = freeze(event)
        ticker = card["ticker"]
        key = ticker, card["period_end"]
        if key in seen:
            raise ValueError(f"duplicate issuer/period {key}")
        seen.add(key)
        pair = event["match"]
        peer = pair["ticker"]
        if not isinstance(peer, str) or not peer.strip() or ticker == peer or not pair["basis"].strip():
            raise ValueError("require a distinct, documented peer")
        release, decision = instant(event["release_at"]), instant(card["decision_at"])
        if max(locked, instant(pair["selected_at"])) >= release:
            excluded["not_precommitted"] += 1
            continue
        if mode == "earnings":
            if card["status"] != "measured":
                excluded["missing_joint_inputs"] += 1
                continue
            arms = card["rules"]
        else:
            if card["metrics"]["risk_change"] is None:
                excluded["missing_comparable_text"] += 1
                continue
            arms = {}
        valid_before = min(
            [instant(event["expires_at"])]
            + [instant(doc["valid_until"]) for doc in card["sources"].values() if "valid_until" in doc]
        )
        i = bisect_right(opens, decision)
        if not 0 < i < len(opens) or decision < closes[i - 1]:
            excluded["outside_overnight_window"] += 1
        elif opens[i] - decision < timedelta(minutes=5) or opens[i] + timedelta(minutes=1) >= valid_before:
            excluded["late_or_expired"] += 1
        else:
            planned[i].append((decision, ticker, peer, card, arms))
    return planned, excluded


def replay(events, sessions, *, locked_at, round_trip_bps, slots, mode="earnings"):
    """Split one initial dollar into slots. Arm-specific balances compound in each slot.

    Equal opportunity set and holding interval, even if a filter stays in cash.
    The peer must be selected by the caller with a documented pre-event rule.
    Text mode records distance alongside outcomes, without choosing a direction.
    """
    if mode not in {"earnings", "text"} or type(slots) is not int or not 1 <= slots <= 1000:
        raise ValueError("invalid mode or slots")
    if not _price(round_trip_bps) or round_trip_bps >= 10000:
        raise ValueError("explicit positive round trip cost required")
    fee = round_trip_bps / 10000
    hold = 60 if mode == "earnings" else 20
    opens, closes = sessions_us(sessions)
    planned, excluded = _plan(events, instant(locked_at), opens, closes, mode)
    policies = ["all", "matched_peer", "positive_momentum"]
    if mode == "earnings":
        policies.extend(["beat", "beat_cash", "beat_raise", "beat_cash_raise"])
    cash = [{name: 1 / slots for name in policies} for _ in range(slots)]
    peaks = dict.fromkeys(policies, 1.0)
    drawdowns = dict.fromkeys(policies, 0.0)
    active: dict[int, dict] = {}
    records = []
    incomplete = False

    for i, session in enumerate(sessions):
        quotes = session.get("quotes", {})
        # Priority is fixed before the opening auction, independent of fill prices.
        blocked = {name for r in active.values() for name in (r["ticker"], r["peer"])}
        for decision, ticker, peer, card, arms in sorted(planned[i], key=lambda r: r[:3]):
            if ticker in blocked or peer in blocked or len(active) == slots:
                excluded["overlap_or_capacity"] += 1
                continue
            asks = [_ask(quotes.get(t, {}), opens[i]) for t in (ticker, peer)]
            if None in asks:
                excluded["missing_paired_ask"] += 1
                continue
            slot = next(s for s in range(slots) if s not in active)
            take = {
                "all": True,
                "matched_peer": True,
                "positive_momentum": _momentum(sessions, i, ticker),
                **arms,
            }
            new_trade = {
                "ticker": ticker,
                "peer": peer,
                "slot": slot,
                "date": str(opens[i].date()),
                "period_end": card["period_end"],
                "decision_at": decision.isoformat(),
                "risk_change": card["metrics"]["risk_change"],
                "take": take,
                "entered_at": (opens[i] + timedelta(minutes=1)).isoformat(),
                "entry_asks": asks,
                "due_index": i + hold - 1,
                "status": "pending",
            }
            records.append(new_trade)
            active[slot] = new_trade
            blocked.update((ticker, peer))

        equity = dict.fromkeys(policies, 0.0)
        for slot, balances in enumerate(cash):
            trade = active.get(slot)
            if not trade:
                for name in policies:
                    equity[name] += balances[name]
                continue
            if i > trade["due_index"]:
                continue  # an unpriced exit occupies its slot permanently
            marks = [quotes.get(trade[t], {}).get("close") for t in ("ticker", "peer")]
            if not all(map(_price, marks)):
                # Do not make the losing name disappear, fill forward, or reuse its cash.
                trade["status"] = "unpriced"
                incomplete = True
                continue
            factors = [
                price / (ask * (1 + fee)) for price, ask in zip(marks, trade["entry_asks"], strict=True)
            ]
            for name in policies:
                value = balances[name]
                if trade["take"][name]:
                    value *= factors[int(name == "matched_peer")]
                equity[name] += value
                if i == trade["due_index"]:
                    balances[name] = value
            if i == trade["due_index"]:
                trade.update(
                    exit_at=closes[i].isoformat(),
                    raw_pct=100 * (marks[0] / trade["entry_asks"][0] - 1),
                    net_pct=100 * (factors[0] - 1),
                    net_vs_peer_pp=100 * (factors[0] - factors[1]),
                )
                if trade["status"] != "unpriced":
                    trade["status"] = "closed"
                del active[slot]
        for name in policies:
            peaks[name] = max(peaks[name], equity[name])
            drawdowns[name] = min(drawdowns[name], equity[name] / peaks[name] - 1)

    settled = bool(records) and not active and not incomplete
    scores: dict[str, dict | None] | None = None
    if settled:
        scores = {}
        for name in policies:
            # Insufficient history invalidates the price baseline on the whole common sample.
            decisions = [r["take"][name] for r in records]
            if None in decisions:
                scores[name] = None
            else:
                scores[name] = {
                    "investments": sum(decisions),
                    "return_pct": 100 * (equity[name] - 1),
                    "max_drawdown_pct": abs(100 * drawdowns[name]),
                }
    return {
        "mode": mode,
        "hold": hold,
        "slots": slots,
        "round_trip_bps": round_trip_bps,
        "eligible_dates": len({r["date"] for r in records}),
        "excluded": dict(sorted(excluded.items())),
        "positions": records,
        "portfolio": scores,
    }
