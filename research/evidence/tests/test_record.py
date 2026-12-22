"""Input boundaries, consensus freezing and independence from future revisions."""

import json
import unittest
from pathlib import Path

from research.evidence.clock import instant
from research.evidence.examples.synthetic import case
from research.evidence.record import freeze
from research.evidence.tests.test_sec import ARGS, document


class EvidenceTest(unittest.TestCase):
    def test_valid_snapshot_and_reordered_documents(self):
        event = case()
        card = freeze(event)
        self.assertTrue(all(card["rules"].values()))
        self.assertAlmostEqual(card["metrics"]["cash_quality"], 0.02)
        self.assertIsNotNone(card["metrics"]["implied_growth"])
        self.assertAlmostEqual(card["metrics"]["interest_cost_to_revenue"], 0.3 / 190)
        event["documents"].reverse()
        self.assertEqual(card, freeze(event))

    def test_future_correction_or_late_consensus_cannot_change_original(self):
        event = case()
        original = freeze(event)
        exp, _, accounts = event["documents"][:3]
        event["documents"] += [
            dict(exp, fields={"eps_expected": 99}, observed_at=event["release_at"]),
            dict(accounts, fields={"cfo": 0}, observed_at="2026-07-03T00:00Z"),
        ]
        self.assertEqual(freeze(event), original)
        event["decision_at"] = "2026-07-03T01:00Z"
        self.assertIsNone(freeze(event)["rules"]["beat_cash"])
        self.assertTrue(freeze(event)["rules"]["beat"])

    def test_expiry_and_withdrawals_do_not_resurrect_previous_versions(self):
        event = case()
        first = event["documents"][0]
        event["documents"].append(
            dict(
                first,
                published_at="2026-07-01T00:00Z",
                observed_at="2026-07-01T01:00Z",
                valid_until=event["decision_at"],
            )
        )
        self.assertEqual(freeze(event)["status"], "abstain")
        self.assertNotIn("expectations", freeze(event)["sources"])

    def test_mixed_basis_and_input_overwrite_rejected(self):
        for update in (
            {"eps_basis": "adjusted"},
            {"guidance_basis": "different year"},
            {"observed_at": "2025-01-01T00:00Z"},
            {"source": ""},
        ):
            event = case()
            event["documents"][1].update(update)
            with self.assertRaises(ValueError):
                freeze(event)
        event = case()
        event["documents"][-1]["fields"]["revenue"] = 1
        with self.assertRaises(ValueError):
            freeze(event)

    def test_no_ambiguous_clock_or_duplicate_version(self):
        self.assertEqual(instant("2026-01-01T14:00+02:00"), instant("2026-01-01T12:00Z"))
        for bad in ("2026-07-02", "2026-07-02T11:00", None):
            with self.assertRaises(ValueError):
                instant(bad)
        event = case()
        event["documents"].append(event["documents"][1])
        with self.assertRaises(ValueError):
            freeze(event)

    def test_10k_adapter_integration(self):
        event = case() | dict(period_end=ARGS["period_end"], cik=ARGS["cik"])
        doc = event["documents"][2]
        del doc["fields"]
        doc.update(accession=ARGS["accession"], prior_end=ARGS["prior_end"], companyfacts=document())
        result = freeze(event)
        self.assertAlmostEqual(result["metrics"]["cash_quality"], 0.01)
        self.assertNotIn("companyfacts", result["sources"]["accounts"])

    def test_real_filing_is_insufficient_for_joint_experiment(self):
        f = Path(__file__).resolve().parents[1] / "examples/entg.json"
        card = freeze(json.loads(f.read_text()))
        self.assertAlmostEqual(card["metrics"]["cash_quality"], (695.4 - 235.6) / 8372.55)
        self.assertEqual(card["missing_for_joint_test"], ["eps_surprise", "guidance_revision"])
        self.assertEqual(card["status"], "abstain")
