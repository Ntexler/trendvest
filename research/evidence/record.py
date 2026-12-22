"""Freeze evidence first. A price tape is never an input to these decisions."""

from datetime import date, datetime
from math import isfinite

from . import context, features
from .clock import instant
from .sec import annual

# Each vintage replaces the whole group. Explicitly empty fields retract a source.
GROUPS = {
    "expectations": {"eps_expected", "prior_guidance", "prior_risk_text", "expected_report_date"},
    "calendar": {"report_date", "prior_report_date"},
    "release": {"eps_actual", "guidance"},
    "accounts": {
        "net_income",
        "cfo",
        "assets",
        "prior_assets",
        "revenue",
        "prior_revenue",
        "inventory",
        "prior_inventory",
        "prior2_inventory",
        "receivables",
        "prior_receivables",
        "prior2_receivables",
        "cogs",
        "prior_cogs",
    },
    "filing": {"risk_text"},
    "valuation": {"enterprise_value", "fcff", "discount_rate", "terminal_growth"},
    "context": set(context.FIELDS) - {"revenue"},
}
PRE = {"expectations", "calendar"}
POST = {"release", "accounts", "filing"}


def _check_basis(fields, sources):
    """Disallow unmatched pairs even when two numbers exist."""
    for actual, expected, basis in (
        ("eps_actual", "eps_expected", "eps_basis"),
        ("guidance", "prior_guidance", "guidance_basis"),
        ("risk_text", "prior_risk_text", "section_basis"),
    ):
        if actual in fields and expected in fields:
            left = sources["filing" if actual == "risk_text" else "release"].get(basis)
            right = sources["expectations"].get(basis)
            if not isinstance(left, str) or not left.strip() or left != right:
                raise ValueError(f"unmatched {basis}")


def _visible(event):
    release = instant(event["release_at"])
    decision = instant(event["decision_at"])
    if not release <= decision < instant(event["expires_at"]):
        raise ValueError("decision outside event window")
    if date.fromisoformat(event["period_end"]) > release.date():
        raise ValueError("financial period has not ended")
    if not isinstance(event["ticker"], str) or not event["ticker"].strip():
        raise ValueError("missing issuer")
    latest: dict[str, tuple[tuple[datetime, datetime], dict]] = {}
    seen = set()
    for doc in event["documents"]:
        group = doc["group"]
        if group not in GROUPS:
            raise ValueError(f"unknown evidence group {group}")
        published, observed = instant(doc["published_at"]), instant(doc["observed_at"])
        if observed < published:
            raise ValueError("observation cannot precede publication")
        if observed > decision or (group in PRE and observed >= release):
            continue
        if group in POST and published < release:
            raise ValueError("report dated before release")
        if not isinstance(doc["source"], str) or not doc["source"].strip():
            raise ValueError("source required")
        if "valid_until" in doc and instant(doc["valid_until"]) <= published:
            raise ValueError("invalid document validity")
        version = (published, observed)
        if (group, version) in seen:
            raise ValueError(f"ambiguous {group} version")
        seen.add((group, version))
        if group not in latest or latest[group][0] < version:
            latest[group] = (version, doc)
    # Once superseded, an expired source cannot revive an older estimate.
    return {
        group: doc
        for group, (_, doc) in latest.items()
        if "valid_until" not in doc or decision < instant(doc["valid_until"])
    }


def _positive(metrics, *keys):
    values = [metrics[k] for k in keys]
    return None if None in values else all(v > 0 for v in values)


def freeze(event):
    """One normalized USD event. Caller certifies issuer, periods and document clocks."""
    docs = _visible(event)
    fields = {}
    for group, doc in docs.items():
        if "companyfacts" in doc:
            if group != "accounts" or "fields" in doc:
                raise ValueError("Companyfacts must be the sole accounts source")
            values = annual(
                doc["companyfacts"],
                cik=event["cik"],
                accession=doc["accession"],
                period_end=event["period_end"],
                prior_end=doc["prior_end"],
            )
        else:
            values = doc["fields"]
        if not isinstance(values, dict) or set(values) - GROUPS[group]:
            raise ValueError(f"unexpected fields in {group}")
        if any(isinstance(v, float) and not isfinite(v) for v in values.values()):
            raise ValueError("non-finite observation")
        fields.update(values)
    _check_basis(fields, docs)
    metrics = {**features.compute(fields), **context.measure(fields)}
    keys = ["eps_surprise", "cash_quality", "guidance_revision"]
    rules = {
        "beat": _positive(metrics, keys[0]),
        "beat_cash": _positive(metrics, *keys[:2]),
        "beat_raise": _positive(metrics, keys[0], keys[2]),
        "beat_cash_raise": _positive(metrics, *keys),
    }
    return {
        "note": event.get("note"),
        "ticker": event["ticker"],
        "period_end": event["period_end"],
        "decision_at": instant(event["decision_at"]).isoformat(),
        "metrics": metrics,
        "rules": rules,
        "missing_for_joint_test": [k for k in keys if metrics[k] is None],
        "status": "abstain" if rules["beat_cash_raise"] is None else "measured",
        "sources": {
            group: {k: v for k, v in doc.items() if k not in ("fields", "companyfacts")}
            for group, doc in docs.items()
        },
    }
