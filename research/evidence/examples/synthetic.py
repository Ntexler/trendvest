"""Generate deterministic test data only. No observed market prices or historical forecasts."""

import json
from datetime import timedelta

import exchange_calendars as calendars


def case():
    before = "2026-06-30T19:00:00Z"
    release = "2026-07-02T20:05:00Z"
    issued = "2026-07-02T20:10:00Z"

    def doc(group, at, fields, **basis):
        return dict(
            group=group, published_at=at, observed_at=at, source=f"synthetic:{group}", fields=fields, **basis
        )

    units = dict(eps_basis="GAAP diluted USD Q2 2026", guidance_basis="2026 sales midpoint USD")
    return dict(
        ticker="XYZ",
        period_end="2026-06-30",
        release_at=release,
        decision_at="2026-07-02T21:00Z",
        expires_at="2026-07-06T14:00Z",
        note="Synthetic issuer, release and prices",
        match=dict(
            ticker="ABC", basis="synthetic same industry and prior momentum bucket", selected_at=before
        ),
        documents=[
            doc(
                "expectations",
                before,
                dict(eps_expected=1, prior_guidance=200, prior_risk_text="Products depend on two suppliers"),
                **units,
                section_basis="Item 1A",
            ),
            doc("release", release, dict(eps_actual=1.2, guidance=205), **units),
            doc("accounts", issued, dict(assets=110, prior_assets=90, cfo=12, net_income=10, revenue=190)),
            doc(
                "filing",
                issued,
                dict(risk_text="Products depend on a single supplier"),
                section_basis="Item 1A",
            ),
            doc(
                "valuation",
                issued,
                dict(fcff=8, enterprise_value=120, discount_rate=0.10, terminal_growth=0.03),
            ),
            doc(
                "context",
                issued,
                dict(analyst_up=5, analyst_down=1, unhedged_floating_debt=30, rate_shock_bps=100),
            ),
        ],
    )


def tape():
    bars = []
    calendar = calendars.get_calendar("XNYS", start="2026-07-02", end="2026-11-02")
    for i, row in enumerate(calendar.schedule.itertuples()):

        def quote(last, at=row.open):
            return dict(ask=100, ask_at=(at + timedelta(minutes=1)).isoformat(), close=last)

        bars.append(
            dict(
                open_at=row.open.isoformat(),
                close_at=row.close.isoformat(),
                quotes={"XYZ": quote(90 if i == 2 else 110), "ABC": quote(102)},
            )
        )
    return bars


def example():
    return dict(events=[case()], sessions=tape(), locked_at="2026-06-01T00:00Z", round_trip_bps=10, slots=1)


if __name__ == "__main__":
    print(json.dumps(example(), indent=2))
