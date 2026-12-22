import unittest

from research.evidence import context


class ContextTests(unittest.TestCase):
    def test_units_and_signs(self):
        fields = dict(
            analyst_up=3,
            analyst_down=1,
            nonroutine_buyers_30d=2,
            short_interest_shares=60,
            adv_shares=30,
            prior_short_interest_shares=60,
            prior_adv_shares=20,
            government_net_obligations=-8,
            revenue=100,
            fund_redemption_exposure=80,
            adv_value=40,
            opening_bid_size=10,
            opening_ask_size=30,
            rate_shock_bps=-100,
            unhedged_floating_debt=50,
        )
        self.assertEqual(set(fields), context.FIELDS)
        self.assertEqual(
            context.measure(fields),
            dict(
                analyst_disagreement=0.5,
                days_to_cover_change=-1,
                insider_buyers_30d=2,
                obligations_to_revenue=-0.08,
                redemption_days=2,
                opening_imbalance=-0.5,
                interest_cost_to_revenue=-0.005,
            ),
        )

    def test_invalid_missing_and_zero(self):
        blank = context.measure({})
        self.assertTrue(all(x is None for x in blank.values()))
        self.assertEqual(
            context.measure(
                dict(
                    analyst_up=0,
                    analyst_down=0,
                    opening_bid_size=-1,
                    opening_ask_size=10,
                    nonroutine_buyers_30d=1.5,
                    fund_redemption_exposure=True,
                    adv_value=1,
                    revenue=0,
                    government_net_obligations=30,
                    adv_shares=float("nan"),
                )
            ),
            blank,
        )
        self.assertEqual(context.measure({"nonroutine_buyers_30d": 0})["insider_buyers_30d"], 0)
