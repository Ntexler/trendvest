import unittest
from datetime import date, timedelta
from pathlib import Path

from research.evidence.timing import _dates, _outcome, audit


class TimingTest(unittest.TestCase):
    def setUp(self):
        self.first = date(2022, 1, 7)  # Friday
        self.stamps = [f"{self.first + timedelta(weeks=k)}T21:00:00Z" for k in (0, 13, 26, 39)]

    def test_annual_drift_and_prefix_invariance(self):
        for weeks, expected in [(51, "early"), (52, "usual"), (53, "late")]:
            day = self.first + timedelta(weeks=weeks)
            # 01:00 UTC Saturday = Friday in New York
            stamps = self.stamps + [f"{day + timedelta(days=1)}T01:00:00Z"]
            self.assertEqual(list(_dates(stamps))[-1], (day, expected))
            self.assertEqual(list(_dates(stamps + ["2023-04-01T20:00:00Z"]))[:5], list(_dates(stamps)))

    def test_duplicate_or_irregular_quarters_excluded(self):
        stamps = self.stamps + ["2023-01-06T21:00:00Z"]
        for history in [stamps + stamps[:1], stamps[:-1], stamps[:3] + ["2022-11-30T13:00:00Z"] + stamps[4:]]:
            self.assertIsNone(list(_dates(history))[-1][1])

    def test_following_week_exact_exit_and_benchmark(self):
        dates = {self.first + timedelta(weeks=i): i for i in range(6)}
        stock = [1, 100, 50, 55, 60, 110]
        index = [1, 200, 50, 55, 60, 210]
        for release in (self.first, self.first - timedelta(days=4)):
            raw, excess = _outcome(release, dates, stock, index)
            self.assertAlmostEqual(raw, 10)
            self.assertAlmostEqual(excess, 5)
        index[5] = None
        self.assertIsNone(_outcome(self.first, dates, stock, index))
        del dates[self.first + timedelta(weeks=1)]
        self.assertIsNone(_outcome(self.first, dates, stock, stock))

    def test_cache_partition(self):
        result = audit(Path(__file__).resolve().parents[2])
        self.assertEqual(result["benchmark"], "^SOX")
        self.assertGreater(result["events"], 0)
        for group, overall in result["all"].items():
            self.assertEqual(
                overall["events"], sum(result[k][group]["events"] for k in ("before", "on_or_after"))
            )
