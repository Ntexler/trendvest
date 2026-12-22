import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from research.evidence.graph import audit, neighbours_at

AT = "2024-04-03T10:00:00Z"
EDGE = dict(
    supplier="S",
    customer="C",
    source_url="https://example.org/filing",
    published_at="2024-04-01T10:00:00Z",
    observed_at=AT,
    evidence_year=2023,
    share_year=2023,
    share_pct=10,
    critical=1,
    critical_basis="documented",
)


class GraphTest(unittest.TestCase):
    def test_both_clocks_and_direction(self):
        self.assertEqual(neighbours_at("C", AT, [EDGE]), [("S", "supplier")])
        self.assertEqual(neighbours_at("S", AT, [EDGE]), [("C", "customer")])
        for change in (
            dict(observed_at=None),
            dict(published_at=None),
            dict(observed_at="2024-04-03T12:01:00+02:00"),
            dict(share_year=2025),
            dict(share_pct=9),
            dict(source_url=""),
        ):
            self.assertEqual(neighbours_at("C", AT, [EDGE | change]), [])
        self.assertEqual(neighbours_at("S", AT, [EDGE | dict(critical_basis="judgment")]), [])
        with self.assertRaises(ValueError):
            neighbours_at("C", "2024-04-04", [EDGE])

    def test_revision_replaces_prior_share_only_after_receipt(self):
        revised = EDGE | dict(published_at=AT, observed_at="2024-04-04T08:00:00Z", share_pct=2)
        for history in ([revised, EDGE], [EDGE, revised]):
            self.assertEqual(neighbours_at("C", AT, history), [("S", "supplier")])
            self.assertEqual(neighbours_at("C", revised["observed_at"], history), [])

    def test_match_before_averaging_and_remove_initial_response(self):
        pair = dict(
            source="C",
            relation="supplier",
            event=1,
            date=pd.Timestamp("2024-04-03"),
            decision_at=AT,
            linked_d0=3,
            linked_d5=1,
            placebo_d0=0,
            placebo_d5=-1,
        )
        pairs = pd.DataFrame(
            [
                pair | dict(target="S"),
                pair | dict(target="T"),
                pair | dict(target="U", linked_d5=-100, placebo_d5=None),
                pair | dict(target="S", event=2, linked_d5=-1, placebo_d5=1),
            ]
        )
        edges = pd.DataFrame([EDGE, EDGE | dict(supplier="T", share_year=2025), EDGE | dict(supplier="U")])
        with patch("research.evidence.graph.pd.read_csv", side_effect=[edges, pairs]):
            result = audit(Path("."))
        self.assertEqual(result["supplier_share_after_event_year"], 1)
        self.assertEqual(result["matched"]["rows"], 3)
        self.assertEqual(result["matched"]["events"], 2)
        self.assertEqual(result["matched"]["d0_5"]["lift_pp"], 0)
        self.assertEqual(result["matched"]["d1_5"]["lift_pp"], -50)
        self.assertIsNone(result["matched"]["d1_5"]["ci95_pp"])
        self.assertEqual(result["strict"]["rows"], 2)

    def test_legacy_years_never_authorize_a_decision(self):
        result = audit(Path(__file__).resolve().parents[2])
        self.assertGreater(result["matched"]["events"], result["earlier_years_only"]["events"])
        self.assertGreater(result["earlier_years_only"]["events"], 0)
        self.assertEqual(result["strict"]["events"], 0)
        self.assertIsNone(result["strict"]["d1_5"])
