import json
import unittest

from research.evidence import monthly


class MonthlyTests(unittest.TestCase):
    def setUp(self):
        self.series = {f"2024-{i:02}": 100 for i in range(1, 13)}
        self.series.update({"2025-01": 150, "2025-02": 150, "2025-03": 300})

    def score(self, values):
        return monthly.evaluate({"XYZ": {"series": values}})["issuers"]["XYZ"]

    def test_calendar_year_ratio_and_common_target(self):
        before = self.score(self.series)
        self.assertEqual(before["target_period"], "2025-04")
        self.assertEqual(before["forecast_twd"], {"last": 300, "seasonal": 200, "blend": 250})
        self.assertEqual(before["matched"], 0)
        self.series["2025-04"] = 250
        result = self.score(self.series)
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["mape_pct"], {"last": 20, "seasonal": 20, "blend": 0})
        self.assertEqual(result, self.score(dict(reversed(self.series.items()))))

    def test_no_target_or_future_inputs(self):
        history = {i: 1 for i in range(15)}
        self.assertEqual(
            monthly._forecast(history, 15), monthly._forecast({**history, 15: 999, 16: 1000}, 15)
        )

    def test_missing_month_never_compresses_calendar(self):
        del self.series["2025-02"]
        self.assertIsNone(self.score(self.series)["forecast_twd"])
        self.series["2025-04"] = 250
        result = self.score(self.series)
        self.assertEqual((result["possible"], result["matched"]), (1, 0))

    def test_bad_data_or_no_history(self):
        for value in (None, 0, -1, True, float("nan")):
            self.assertIsNone(self.score(self.series | {"2025-03": value})["forecast_twd"])
        self.assertIsNone(self.score({})["target_period"])
        json.dumps(self.score({}), allow_nan=False)
        with self.assertRaises(ValueError):
            self.score({"2025-13": 1})
