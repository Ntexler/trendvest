"""Offline reanalysis of the stored semiconductor shock study.

The controls and signed, normalized responses are frozen upstream. Even the
strict arm checks link availability only: it cannot repair the original
control universe or turn close-to-close z scores into executable returns.
"""

from __future__ import annotations

from datetime import datetime
from math import sqrt
from pathlib import Path

import numpy as np
import pandas as pd

from .clock import instant


def neighbours_at(source, decision_at, snapshots):
    """Return (target, relation) pairs using the newest known full disclosure.

    Each mapping describes one supplier/customer pair. published_at and
    observed_at cover the *whole* snapshot including the disclosed revenue
    share or documented dependency. Separate documents require a new snapshot
    with the later clocks. A newer disclosure supersedes the previous one
    even when it no longer meets the threshold. No year-only fallback.
    """
    cutoff = instant(decision_at)
    latest: dict[tuple[str, str], tuple[tuple[datetime, datetime], dict]] = {}
    seen = set()
    for row in snapshots:
        pair = row["supplier"], row["customer"]
        if source not in pair or not row.get("published_at") or not row.get("observed_at"):
            continue
        version = instant(row["published_at"]), instant(row["observed_at"])
        if not version[0] <= version[1] <= cutoff:
            continue
        if (pair, version) in seen:
            raise ValueError(f"Ambiguous disclosure for {pair}")
        seen.add((pair, version))
        if pair not in latest or version > latest[pair][0]:
            latest[pair] = version, row

    result = set()
    for (supplier, customer), ((published, _), row) in latest.items():
        if not (row.get("source_url") or "").strip():
            continue
        if source == supplier:
            if row.get("critical") == 1 and row.get("critical_basis") == "documented":
                result.add((customer, "customer"))
        elif row.get("share_year") and row.get("share_pct") is not None:
            if 0 < row["share_year"] <= published.year and 10 <= row["share_pct"] <= 100:
                result.add((supplier, "supplier"))
    return sorted(result)


def _horizon(linked, placebo, dates):
    # Resample whole calendar months to keep co-occurring shocks together.
    diff = (linked > 0).astype(int) - (placebo > 0).astype(int)
    months = diff.groupby(dates.dt.to_period("M")).agg(["sum", "count"])
    interval = None
    if len(months) > 1:
        draws = np.random.default_rng(20261222).integers(len(months), size=(10_000, len(months)))
        means = months["sum"].to_numpy()[draws].sum(1) / months["count"].to_numpy()[draws].sum(1)
        interval = np.percentile(100 * means, [2.5, 97.5]).round(3).tolist()
    return {
        "linked_positive": int((linked > 0).sum()),
        "placebo_positive": int((placebo > 0).sum()),
        "lift_pp": round(float(diff.mean() * 100), 3),
        "ci95_pp": interval,
        "mean_z_spread": round(float((linked - placebo).mean()), 4),
    }


def _arm(rows):
    result = {"rows": len(rows), "events": 0, "months": 0, "d0_5": None, "d1_5": None}
    if rows.empty:
        return result
    # Mean over the same matched neighbours on both sides, one vote per shock.
    ev = rows.groupby(["date", "source", "event"]).mean(numeric_only=True).reset_index()
    result["events"] = len(ev)
    result["months"] = ev.date.dt.to_period("M").nunique()
    result["d0_5"] = _horizon(ev.linked_d5, ev.placebo_d5, ev.date)

    def later(side):
        # shocks.response divides the cumulative sum at h by sqrt(h+1).
        return (ev[side + "_d5"] * sqrt(6) - ev[side + "_d0"]) / sqrt(5)

    result["d1_5"] = _horizon(later("linked"), later("placebo"), ev.date)
    return result


def audit(research: Path) -> dict:
    base = research / "supply_chain"
    edges = pd.read_csv(base / "data/chips/edges.csv", comment="#")
    pairs = pd.read_csv(base / "results/chips/shock_pairs.csv", parse_dates=["date"])
    if not pairs.relation.isin(["supplier", "customer"]).all():
        raise ValueError("Unknown shock direction")
    if pairs.duplicated(["date", "source", "event", "target", "relation"]).any():
        raise ValueError("Duplicate shock pair")

    up = pairs.relation.eq("supplier")
    pairs["supplier"] = pairs.target.where(up, pairs.source)
    pairs["customer"] = pairs.source.where(up, pairs.target)
    rows = pairs.merge(edges, on=["supplier", "customer"], how="left", validate="many_to_one")
    supplier = rows.relation.eq("supplier")
    later_share = supplier & rows.share_year.gt(rows.date.dt.year)
    measures = ["linked_d0", "placebo_d0", "linked_d5", "placebo_d5"]
    paired = rows[np.isfinite(rows[measures]).all(axis=1)]
    year = paired.date.dt.year
    proxy = paired.evidence_year.lt(year) & (paired.relation.eq("customer") | paired.share_year.lt(year))

    # The archived pairs have dates, not decision timestamps. Never invent
    # a timestamp (including midnight) to allow a historical observation.
    strict: list[int] = []
    snapshots = edges.astype(object).where(edges.notna(), None).to_dict("records")
    if "decision_at" in paired:
        for (source, at), group in paired.groupby(["source", "decision_at"]):
            # The decision clock is supplied in the source session's offset.
            # A later replay timestamp cannot qualify an old event.
            if not group.date.dt.date.eq(pd.Timestamp(at).date()).all():
                raise ValueError("decision_at must be on the source session date")
            allowed = set(neighbours_at(source, at, snapshots))
            strict.extend(r.Index for r in group.itertuples() if (r.target, r.relation) in allowed)
    return {
        "rows": len(rows),
        "supplier_rows": int(supplier.sum()),
        "supplier_share_after_event_year": int(later_share.sum()),
        "unmatched_or_incomplete": len(rows) - len(paired),
        "matched": _arm(paired),
        "earlier_years_only": _arm(paired[proxy]),
        "strict": _arm(paired.loc[strict]),
        "missing_clocks": sorted({"published_at", "observed_at"} - set(edges))
        + ([] if "decision_at" in pairs else ["decision_at"]),
    }
