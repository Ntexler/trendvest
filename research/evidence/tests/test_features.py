import json
import unittest

from research.evidence.features import compute


class EconomicFeatures(unittest.TestCase):
    def test_loss_beats_expectations_while_outlook_falls(self):
        row = compute(dict(eps_actual=-1, eps_expected=-2, guidance=90, prior_guidance=100))
        self.assertEqual(row["eps_surprise"], 1)
        self.assertEqual(row["eps_surprise_pct"], 50)
        self.assertEqual(row["guidance_revision_pct"], -10)
        row = compute(dict(eps_actual=1, eps_expected=0))
        self.assertEqual(row["eps_surprise"], 1)
        self.assertIsNone(row["eps_surprise_pct"])

    def test_cash_and_working_capital(self):
        data = dict(
            cfo=10,
            net_income=20,
            assets=120,
            prior_assets=80,
            revenue=120,
            prior_revenue=100,
            cogs=60,
            prior_cogs=50,
            inventory=30,
            prior_inventory=20,
            prior2_inventory=10,
            receivables=24,
            prior_receivables=16,
            prior2_receivables=12,
        )
        row = compute(data)
        self.assertAlmostEqual(row["cash_quality"], -0.1)
        self.assertAlmostEqual(row["inventory_gap_pp"], 30)
        self.assertAlmostEqual(row["receivables_gap_pp"], 30)
        self.assertAlmostEqual(row["inventory_days_change"], 365 * (25 / 60 - 15 / 50))
        self.assertAlmostEqual(row["collection_days_change"], 365 * (20 / 120 - 14 / 100))
        row = compute({**data, "prior_inventory": 0, "prior_cogs": -10, "prior_assets": 0})
        self.assertIsNone(row["inventory_gap_pp"])
        self.assertIsNone(row["inventory_days_change"])
        self.assertIsNone(row["cash_quality"])
        self.assertIsNotNone(row["collection_days_change"])

    def test_text_measures_change_not_direction(self):
        prior = "We may lose a customer."

        def row(text):
            return compute(dict(prior_risk_text=prior, risk_text=text))["risk_change"]

        self.assertEqual(row("WE may lose, a    customer"), 0)
        self.assertGreater(row("We lost a customer"), 0)
        self.assertIsNone(row(" "))
        self.assertIsNone(row(None))

    def test_calendar_days_are_distinct_from_schedule_revisions(self):
        data = dict(
            report_date="2024-03-01", expected_report_date="2024-02-28", prior_report_date="2024-03-03"
        )
        row = compute(data)
        self.assertEqual(row["report_shift_days"], 2)
        self.assertEqual(row["reschedule_days"], -2)
        for bad in ("2023-02-29", "20240301", True):
            self.assertIsNone(compute({**data, "report_date": bad})["reschedule_days"])

    def test_reverse_dcf_perpetuity_and_rate_sensitivity(self):
        # Growing at 3% from the first cash flow forever implies the same five-year CAGR.
        data = dict(fcff=100, enterprise_value=103 / 0.07, discount_rate=0.1, terminal_growth=0.03)
        row = compute(data)
        self.assertAlmostEqual(row["implied_growth"], 0.03)
        self.assertLess(row["implied_growth_low_rate"], row["implied_growth"])
        self.assertLess(row["implied_growth"], row["implied_growth_high_rate"])
        for invalid in (
            dict(fcff=-1),
            dict(enterprise_value=0),
            dict(terminal_growth=0.1),
            dict(enterprise_value=1e19),
        ):
            self.assertIsNone(compute({**data, **invalid})["implied_growth"])
        for terminal in (0.09, 0.095):
            row = compute({**data, "terminal_growth": terminal})
            self.assertIsNone(row["implied_growth_low_rate"])
            self.assertIsNotNone(row["implied_growth"])

    def test_invalid_inputs_are_local_and_json_safe(self):
        self.assertTrue(all(v is None for v in compute({}).values()))
        for bad in (float("nan"), True, -float("inf"), "100", 10**400, None):
            row = compute(dict(eps_actual=bad, eps_expected=2, guidance=12, prior_guidance=12))
            self.assertIsNone(row["eps_surprise"])
            self.assertEqual(row["guidance_revision"], 0)
            json.dumps(row, allow_nan=False)
