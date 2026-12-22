"""Synthetic SEC Companyfacts fixtures. All amounts are unscaled USD."""

import unittest

from research.evidence.features import compute
from research.evidence.sec import annual

ACC = "0000000001-25-000100"
ARGS = dict(cik=1234, accession=ACC, period_end="2024-12-31", prior_end="2023-12-31")


def fact(value, end="2024-12-31", **kwargs):
    return dict(accn=ACC, form="10-K", fp="FY", end=end, val=value) | kwargs


def document():
    rows = {
        "Assets": [fact(1_200_000), fact(800_000, "2023-12-31")],
        "NetCashProvidedByUsedInOperatingActivities": [fact(30_000, start="2024-01-01")],
        "NetIncomeLoss": [fact(20_000, start="2024-01-01"), fact(999, start="2024-10-01")],
        "Revenues": [fact(300_000, start="2024-01-01"), fact(250_000, "2023-12-31", start="2023-01-01")],
        "InventoryNet": [fact(15_000), fact(10_000, "2023-12-31")],
    }
    gaap = {tag: {"units": {"USD": data}} for tag, data in rows.items()}
    return {"cik": 1234, "facts": {"us-gaap": gaap}}


class Companyfacts(unittest.TestCase):
    def test_annual_vs_quarterly_and_other_accessions(self):
        doc = document()
        net = doc["facts"]["us-gaap"]["NetIncomeLoss"]["units"]["USD"]
        net.extend([dict(net[0]), dict(net[0], accn="0000000001-26-000002", form="10-K/A", val=0)])
        result = annual(doc, **ARGS)
        self.assertEqual(result["net_income"], 20_000)
        self.assertEqual(result["prior_assets"], 800_000)
        self.assertAlmostEqual(compute(result)["cash_quality"], 0.01)
        self.assertAlmostEqual(compute(result)["inventory_gap_pp"], 30)

    def test_wrong_issuer_accession_or_period(self):
        for change in [
            dict(cik=100),
            dict(accession="0000000001-26-000001"),
            dict(prior_end="2023-12-30"),
            dict(period_end="2023-12-31", prior_end="2022-12-31"),
        ]:
            with self.assertRaises(ValueError):
                annual(document(), **(ARGS | change))

    def test_no_borrowing_prior_assets_or_amended_facts(self):
        for change in [
            dict(accn="0000000001-24-000001"),
            dict(form="10-K/A"),
            dict(fp="Q4"),
            dict(start="2023-01-01"),
            dict(val=True),
            dict(val=float("inf")),
        ]:
            doc = document()
            doc["facts"]["us-gaap"]["Assets"]["units"]["USD"][1].update(change)
            with self.assertRaises(ValueError):
                annual(doc, **ARGS)

    def test_no_quarterly_fallback_or_partial_pairs(self):
        doc = document()
        gaap = doc["facts"]["us-gaap"]
        prior = gaap["Revenues"]["units"]["USD"].pop()
        gaap["SalesRevenueNet"] = {"units": {"USD": [prior]}}
        self.assertNotIn("revenue", annual(doc, **ARGS))
        gaap["NetIncomeLoss"]["units"]["USD"].pop(0)
        with self.assertRaises(ValueError):
            annual(doc, **ARGS)

    def test_52_week_year_starts_after_previous_close(self):
        doc = document()
        gaap = doc["facts"]["us-gaap"]
        for tag in gaap.values():
            for row in tag["units"]["USD"]:
                if row["end"] == "2024-12-31":
                    row["end"] = "2024-12-29"
        params = ARGS | dict(period_end="2024-12-29")
        self.assertEqual(annual(doc, **params)["net_income"], 20_000)
        gaap["NetIncomeLoss"]["units"]["USD"][0]["start"] = "2023-12-31"
        with self.assertRaises(ValueError):
            annual(doc, **params)

    def test_mixed_currency_and_conflicting_values(self):
        for unit, value in [("EUR", 1_200_000), ("USD", 9_999)]:
            doc = document()
            doc["facts"]["us-gaap"]["Assets"]["units"].setdefault(unit, []).append(fact(value))
            with self.assertRaises(ValueError):
                annual(doc, **ARGS)
