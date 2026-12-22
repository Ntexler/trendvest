import json
import unittest
from copy import deepcopy
from datetime import timedelta

from research.evidence.clock import instant
from research.evidence.examples.synthetic import case, example
from research.evidence.study import _momentum, replay


class PairedStudy(unittest.TestCase):
    def setUp(self):
        self.data = example()
        self.bars = self.data["sessions"]
        self.event = self.data["events"][0]

    def test_cost_drawdown_and_common_exposure(self):
        result = replay(**self.data)
        trade, scores = result["positions"][0], result["portfolio"]
        self.assertEqual(trade["date"], "2026-07-06")
        self.assertEqual(trade["exit_at"], self.bars[60]["close_at"])
        self.assertAlmostEqual(trade["net_vs_peer_pp"], 8 / 1.001)
        self.assertAlmostEqual(scores["all"]["return_pct"], 100 * (1.1 / 1.001 - 1))
        self.assertAlmostEqual(scores["all"]["max_drawdown_pct"], 100 * (1 - 90 / 110))
        self.assertEqual(scores["all"], scores["beat_cash_raise"])
        self.assertEqual(scores["matched_peer"]["investments"], 1)
        json.dumps(result, allow_nan=False)

    def test_price_control_uses_only_exact_lagged_closes(self):
        self.assertIsNone(replay(**self.data)["portfolio"]["positive_momentum"])
        history = [{} for _ in range(253)]
        for i, price in ((0, 10), (231, 12), (251, 8), (252, 9)):
            history[i] = {"quotes": {"XYZ": {"close": price}}}
        self.assertTrue(_momentum(history, 252, "XYZ"))
        del history[231]["quotes"]["XYZ"]
        self.assertIsNone(_momentum(history, 252, "XYZ"))

    def test_separately_measure_guidance_and_cash(self):
        self.event["documents"][1]["fields"]["guidance"] = 199
        scores = replay(**self.data)["portfolio"]
        self.assertEqual(scores["beat_cash"], scores["all"])
        self.assertEqual(scores["beat_raise"]["return_pct"], 0)
        self.assertEqual(scores["beat_cash_raise"]["investments"], 0)

    def test_missing_data_do_not_turn_into_zeroes(self):
        self.event["documents"].pop(2)
        result = replay(**self.data)
        self.assertEqual(result["excluded"], {"missing_joint_inputs": 1})
        self.assertIsNone(result["portfolio"])
        text = replay(**self.data, mode="text")
        self.assertEqual(text["positions"][0]["exit_at"], self.bars[20]["close_at"])
        self.assertGreater(text["positions"][0]["risk_change"], 0)

    def test_calendar_holiday_missing_days_and_early_closes(self):
        fake = deepcopy(self.bars[0])
        fake.update(open_at="2026-07-03T13:30Z", close_at="2026-07-03T20:00Z")
        for bad in (
            [self.bars[0], fake] + self.bars[1:],
            self.bars[:3] + self.bars[4:],
            [dict(self.bars[0], close_at="2026-07-02T19:00Z")] + self.bars[1:],
        ):
            with self.assertRaises(ValueError):
                replay(**(self.data | {"sessions": bad}))

    def test_no_backfilled_fill_or_expired_order(self):
        for stamp in ("2026-07-06T13:30Z", "2026-07-06T13:35Z", "2026-07-03T13:31Z"):
            self.bars[1]["quotes"]["ABC"]["ask_at"] = stamp
            self.assertEqual(replay(**self.data)["excluded"], {"missing_paired_ask": 1})
        self.event["expires_at"] = "2026-07-06T13:31Z"
        self.assertEqual(replay(**self.data)["excluded"], {"late_or_expired": 1})

    def test_do_not_score_unfinished_or_unpriced_portfolios(self):
        short = replay(**(self.data | {"sessions": self.bars[:60]}))
        self.assertIsNone(short["portfolio"])
        del self.bars[60]["quotes"]["XYZ"]["close"]
        later = case()
        later.update(
            period_end="2026-09-30",
            release_at="2026-10-01T20:05Z",
            decision_at="2026-10-01T21:00Z",
            expires_at="2026-10-02T15:00Z",
        )
        for doc in later["documents"]:
            if doc["group"] != "expectations":
                doc.update(published_at=later["release_at"], observed_at=later["decision_at"])
        self.data["events"].append(later)
        missing = replay(**self.data)
        self.assertIsNone(missing["portfolio"])
        self.assertEqual(missing["positions"][0]["status"], "unpriced")
        self.assertEqual(missing["excluded"], {"overlap_or_capacity": 1})

    def test_no_post_hoc_matches_or_repeat_events(self):
        self.event["match"]["selected_at"] = self.event["decision_at"]
        self.assertEqual(replay(**self.data)["excluded"], {"not_precommitted": 1})
        self.data["events"].append(case())
        with self.assertRaises(ValueError):
            replay(**self.data)

    def test_holdings_are_invariant_to_future_prices(self):
        first = replay(**self.data)["positions"][0]
        self.bars[60]["quotes"]["XYZ"]["close"] = 50
        second = replay(**self.data)["positions"][0]
        self.assertEqual(first["take"], second["take"])
        self.assertLess(second["net_pct"], 0)
        self.assertGreater(first["net_pct"], 0)
        self.assertEqual(
            instant(first["entered_at"]), instant(self.bars[1]["open_at"]) + timedelta(minutes=1)
        )
