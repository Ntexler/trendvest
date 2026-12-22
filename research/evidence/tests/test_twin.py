"""Synthetic fixtures only. No market downloads or mutable live baseline."""

import unittest

from research.evidence import twin


def session(day, opening=99, ask=100, close=100):
    quote = dict(open=opening, ask=ask, ask_at=f"2026-07-{day}T13:31Z", close=close)
    return dict(
        open_at=f"2026-07-{day}T13:30Z",
        close_at=f"2026-07-{day}T20:00Z",
        quotes={"XYZ": quote, "ABC": quote.copy()},
    )


def signal(day="06", ticker="XYZ", z=3):
    return dict(
        leader="1.T", twin=ticker, z=z, closed_at=f"2026-07-{day}T06:30Z", observed_at=f"2026-07-{day}T07:00Z"
    )


class TwinTests(unittest.TestCase):
    def setUp(self):
        self.bars = [session("02"), session("06"), session("07", close=110)]
        self.opts = dict(
            pairs={("1.T", "XYZ"): ["x:a"], ("1.T", "ABC"): ["x:a"]},
            universe_at="2026-06-01T00:00Z",
            round_trip_bps=10,
            hold=2,
        )

    def run_case(self, *signals, **kwargs):
        return twin.replay(signals or [signal()], self.bars, **(self.opts | kwargs))

    def test_multiple_segments_and_no_unknown_exchange_as_us(self):
        rows = [("1.T", "a"), ("1.T", "b"), ("XYZ", "b"), ("XYZ", "a"), ("X.MISSING", "a")]
        expected = {("1.T", "XYZ"): ["a", "b"]}
        self.assertEqual(twin._pairs(rows), expected)
        self.assertEqual(twin._pairs(reversed(rows)), expected)

    def test_gap_control_same_post_open_ask_cost_and_session_count(self):
        # Prior session Thursday, then Monday/Tuesday. No July 3 or weekend trading.
        for opening, filtered in [(99, 990), (100, 990), (101, 0)]:
            self.bars[1] = session("06", opening=opening)
            result = self.run_case()
            self.assertEqual(result["trades"][0]["exited_at"], "2026-07-07T20:00:00+00:00")
            self.assertAlmostEqual(result["net_pnl_usd"]["no_filter"], 990)
            self.assertAlmostEqual(result["net_pnl_usd"]["gap"], filtered)

    def test_time_guards(self):
        for changed in [
            {"observed_at": "2026-07-06T13:30Z"},
            {"observed_at": "2026-07-06T05:00Z"},
            {"z": 2},
            {"z": float("nan")},
            {"leader": "2.T"},
        ]:
            self.assertEqual(self.run_case(signal() | changed)["trades"], [])
        self.assertEqual(self.run_case(universe_at="2026-07-06T06:31Z")["trades"], [])
        with self.assertRaises(ValueError):
            self.run_case(universe_at="2026-05-31")
        for at in ("2026-07-06T13:30Z", "2026-07-06T14:00Z", None):
            self.bars[1]["quotes"]["XYZ"]["ask_at"] = at
            self.assertEqual(self.run_case()["trades"], [])

    def test_missing_exit_never_rolls_forward(self):
        self.bars[2]["quotes"] = {}
        self.bars.append(session("08", close=150))
        result = self.run_case(signal(), signal("08"))
        self.assertIsNone(result["net_pnl_usd"])
        self.assertEqual(result["reasons"], {"missing_exit": 1, "missing_quote": 1})
        self.assertEqual(result["trades"][0]["status"], "unpriced")

    def test_missing_previous_close_or_insufficient_horizon(self):
        self.bars.pop()
        self.assertEqual(self.run_case()["unsettled"], 1)
        self.assertIsNone(self.run_case()["net_pnl_usd"])
        self.bars[0]["quotes"] = {}
        self.assertEqual(self.run_case()["reasons"], {"missing_quote": 1})

    def test_same_capital_order_invariant_no_open_reuse_before_exit(self):
        batch = [signal(), signal(ticker="ABC"), signal(z=4), signal("07")]
        first = self.run_case(*batch, capital=10010)
        self.assertEqual(first, self.run_case(*reversed(batch), capital=10010))
        self.assertEqual(first["reasons"], {"capital": 1, "duplicate_twin": 1, "holding": 1})
        self.assertEqual(first["trades"][0]["z"], 4)
        self.assertFalse(self.run_case(capital=10000)["trades"])

    def test_reject_duplicate_sessions(self):
        self.bars.append(session("07"))
        with self.assertRaises(ValueError):
            self.run_case()
