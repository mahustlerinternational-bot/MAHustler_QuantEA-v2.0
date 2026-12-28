"""
Unit tests for the MAHustler QuantEA v2.0 reference backtest engine.
Run: python3 -m unittest test_quant_grid -v   (from this directory)
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quant_grid import GridEAConfig, QuantGridEngine, Bar
from synthetic import synthetic_bars


def bar(o, h, l, c, t="0"):
    return Bar(time=t, open=o, high=h, low=l, close=c)


def flat_cfg(**overrides):
    base = dict(
        point=0.0001,          # 4-digit for round numbers
        contract_size=100_000.0,
        spread_points=0.0,     # deterministic fills
        initial_balance=10_000.0,
        grid_mode="buy",
        use_hedging=False,
        use_equity_stopout=True,
        equity_stopout_pct=25.0,
        max_grid_levels=8,
        grid_step_points=10,   # 0.0010
        base_lot=0.10,
        lot_mode="multiplier",
        lot_multiplier=1.3,
        basket_tp_money=30.0,
        use_trailing=True,
        trail_start_money=20.0,
        trail_giveback_money=10.0,
    )
    base.update(overrides)
    return GridEAConfig(**base)


class GridSpacingTest(unittest.TestCase):
    def test_anchor_opens_on_first_bar(self):
        eng = QuantGridEngine(flat_cfg())
        eng.on_bar(bar(1.1000, 1.1001, 1.0999, 1.1000))
        self.assertEqual(len(eng.positions), 1)
        self.assertEqual(eng.positions[0].side, "buy")
        self.assertAlmostEqual(eng.positions[0].lots, 0.10)

    def test_no_add_before_step(self):
        eng = QuantGridEngine(flat_cfg())
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        # drop 0.0009 < step 0.0010 -> no grid add
        eng.on_bar(bar(1.1000, 1.1000, 1.0991, 1.0993))
        buys = [p for p in eng.positions if p.side == "buy"]
        self.assertEqual(len(buys), 1)

    def test_add_at_step_and_level_lot(self):
        eng = QuantGridEngine(flat_cfg())
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        # low pierces 1.0990 -> grid level 2 opens at the trigger price
        eng.on_bar(bar(1.1000, 1.1000, 1.0985, 1.0988))
        buys = [p for p in eng.positions if p.side == "buy"]
        self.assertEqual(len(buys), 2)
        self.assertAlmostEqual(buys[-1].open_price, 1.0990, places=6)
        self.assertAlmostEqual(buys[-1].lots, 0.13, places=6)

    def test_max_levels_respected(self):
        eng = QuantGridEngine(flat_cfg(max_grid_levels=3))
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        eng.on_bar(bar(1.1000, 1.1000, 1.0800, 1.0850))  # violent dump
        buys = [p for p in eng.positions if p.side == "buy"]
        self.assertLessEqual(len(buys), 3)

    def test_level_lot_progression(self):
        eng = QuantGridEngine(flat_cfg())
        self.assertAlmostEqual(eng._level_lots(0), 0.10, places=2)
        self.assertAlmostEqual(eng._level_lots(1), 0.13, places=2)
        self.assertAlmostEqual(eng._level_lots(2), 0.16, places=2)


class BasketTPAndTrailingTest(unittest.TestCase):
    def test_basket_tp_closes_all(self):
        eng = QuantGridEngine(flat_cfg(basket_tp_money=30.0))
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        eng.on_bar(bar(1.1000, 1.1031, 1.1000, 1.1030))  # +0.0030 -> $30 on 0.1 lot
        self.assertIn("basket TP", [e.reason for e in eng.close_events])
        self.assertGreater(eng.balance, 10_030.0 - 0.01)

    def test_trailing_arms_and_exits_on_giveback(self):
        eng = QuantGridEngine(flat_cfg(basket_tp_money=0.0,
                                       trail_start_money=20.0,
                                       trail_giveback_money=10.0))
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        eng.on_bar(bar(1.1000, 1.1025, 1.1000, 1.1025))  # +$25 -> peak 25, armed
        self.assertEqual(len(eng.positions), 1)          # arming alone must NOT close
        eng.on_bar(bar(1.1025, 1.1016, 1.1010, 1.1011))  # profit now $11 <= 25-10 -> trail exit
        self.assertIn("trailing stop", [e.reason for e in eng.close_events])
        self.assertGreater(eng.balance, 10_000.0)

    def test_trailing_does_not_fire_below_arm_threshold(self):
        eng = QuantGridEngine(flat_cfg(basket_tp_money=0.0,
                                       trail_start_money=50.0))
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        eng.on_bar(bar(1.1000, 1.1015, 1.1000, 1.1015))  # only +$15, below arm level
        eng.on_bar(bar(1.1015, 1.1010, 1.1000, 1.1001))  # dips to breakeven - trail must NOT fire
        self.assertEqual(len(eng.positions), 1)


class HedgeTest(unittest.TestCase):
    def test_hedge_opens_at_loss_trigger_and_closes_on_recovery(self):
        eng = QuantGridEngine(flat_cfg(use_hedging=True,
                                       grid_step_points=10_000,  # effectively no grid adds
                                       hedge_trigger_money=100.0,
                                       hedge_close_loss_money=5.0,
                                       basket_tp_money=0.0,
                                       use_trailing=False))
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        # drop 0.0100 -> -$100 floating on 0.10 lot -> hedge sell opens
        eng.on_bar(bar(1.1000, 1.1000, 1.0900, 1.0900))
        hedges = [p for p in eng.positions if p.is_hedge]
        self.assertEqual(len(hedges), 1)
        self.assertEqual(hedges[0].side, "sell")
        self.assertAlmostEqual(hedges[0].lots, 0.10)
        # recover to within $5 of breakeven -> hedge closes
        eng.on_bar(bar(1.0900, 1.0996, 1.0900, 1.0996))
        hedges = [p for p in eng.positions if p.is_hedge]
        self.assertEqual(len(hedges), 0)


class SafetyTest(unittest.TestCase):
    def test_equity_stopout_closes_all_and_halts(self):
        eng = QuantGridEngine(flat_cfg(use_hedging=False,
                                       use_equity_stopout=True,
                                       equity_stopout_pct=0.0,
                                       equity_stopout_money=50.0,
                                       basket_tp_money=0.0,
                                       use_trailing=False))
        eng.on_bar(bar(1.1000, 1.1000, 1.1000, 1.1000))
        eng.on_bar(bar(1.1000, 1.1000, 1.0930, 1.0930))  # -$70 > $50 limit
        self.assertTrue(eng.halted)
        self.assertEqual(len(eng.positions), 0)
        self.assertEqual(eng.stopout_events, 1)
        n_pos = len(eng.positions)
        eng.on_bar(bar(1.0930, 1.0930, 1.0930, 1.0930))  # halted: no new anchor
        self.assertEqual(len(eng.positions), n_pos)


class SmokeTest(unittest.TestCase):
    def test_synthetic_run_is_deterministic(self):
        r1 = self._run(9000)
        r2 = self._run(9000)
        self.assertEqual(r1["final_balance"], r2["final_balance"])
        self.assertEqual(r1["close_events"], r2["close_events"])

    def test_synthetic_run_completes(self):
        res = self._run(5000)
        self.assertIn("net_profit", res)
        self.assertGreaterEqual(res["close_events"], 0)

    @staticmethod
    def _run(n):
        bars = synthetic_bars(n, seed=42)
        cfg = GridEAConfig(point=0.00001, spread_points=8.0, grid_mode="both")
        eng = QuantGridEngine(cfg)
        for b in bars:
            eng.on_bar(b)
        assert len(eng.equity_curve) == n
        return eng.result()


if __name__ == "__main__":
    unittest.main()
