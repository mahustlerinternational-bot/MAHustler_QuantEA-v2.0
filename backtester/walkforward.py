#!/usr/bin/env python3
"""
Walk-forward validator for the MAHustler QuantEA reference engine.

The point of this tool is to DISPROVE edge, not to manufacture it. It
trains grid-search parameter combos on earlier bars and tests them on the
*next* out-of-sample bars. A combo that only wins in-sample is noise.

Usage:
  python3 walkforward.py --synthetic --bars 30000 --seed 7
  python3 walkforward.py --csv XAUUSD_M1.csv --folds 4

Interpretation printed at the end: if zero combinations are profitable in
EVERY out-of-sample fold, the strategy has no robust parameterization on
this data - which is the correct, evidence-based answer, not a bug.
Only trade live after results survive this AND a >=8-12 month real-tick
MetaTrader test AND a demo forward test.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quant_grid import GridEAConfig, QuantGridEngine, load_csv
from synthetic import synthetic_bars

# Grid to explore - keep it small so results are not drowned in
# multiple-testing noise. Edit freely.
STEP_POINTS = [300, 500, 800]
LEVELS = [4, 6]
LOT_MODES = ["fixed", "additive"]
ATR_MULTS = [0.0, 0.4]          # 0.0 = ATR step disabled
TREND_FILTERS = [True, False]


def make_cfg(base_point, contract, spread, fold_kwargs):
    atr_mult = fold_kwargs.pop("atr_mult")
    cfg = GridEAConfig(
        grid_step_points=fold_kwargs["step_points"],
        max_grid_levels=fold_kwargs["levels"],
        lot_mode=fold_kwargs["lot_mode"],
        use_atr_step=atr_mult > 0.0,
        atr_step_multiplier=atr_mult if atr_mult > 0 else 0.4,
        use_trend_filter=fold_kwargs["trend_filter"],
        base_lot=0.03,
        point=base_point,
        contract_size=contract,
        spread_points=spread,
        grid_mode="both",
    )
    return cfg


def run(bars, cfg):
    eng = QuantGridEngine(cfg)
    for b in bars:
        eng.on_bar(b)
    return eng.result()


def main() -> int:
    p = argparse.ArgumentParser()
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--synthetic", action="store_true")
    src.add_argument("--csv", metavar="PATH")
    p.add_argument("--bars", type=int, default=30000)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--start-price", type=float, default=2400.0)
    p.add_argument("--point", type=float, default=0.01)
    p.add_argument("--contract-size", type=float, default=100.0)
    p.add_argument("--spread-points", type=float, default=30.0)
    p.add_argument("--folds", type=int, default=4)
    args = p.parse_args()

    bars = synthetic_bars(args.bars, seed=args.seed, start_price=args.start_price) \
        if args.synthetic else load_csv(args.csv)

    fold_len = len(bars) // args.folds
    folds = [bars[i * fold_len:(i + 1) * fold_len] for i in range(args.folds)]
    print(f"bars={len(bars)} folds={args.folds} fold_len={fold_len}")

    combos = list(itertools.product(STEP_POINTS, LEVELS, LOT_MODES, ATR_MULTS, TREND_FILTERS))
    print(f"combinations={len(combos)}")

    # rolling walk-forward: optimize on folds[:i], test on folds[i]
    oos_records = []
    for i in range(1, args.folds):
        train = [b for f in folds[:i] for b in f]
        test = folds[i]

        scored = []
        for step, lvl, mode, atr_m, trend in combos:
            common = dict(step_points=step, levels=lvl, lot_mode=mode,
                          atr_mult=atr_m, trend_filter=trend)
            r_train = run(train, make_cfg(args.point, args.contract_size, args.spread_points, dict(common)))
            scored.append((r_train["net_profit"], common))
        scored.sort(key=lambda x: x[0], reverse=True)
        best_train_net, best = scored[0]

        r_test = run(test, make_cfg(args.point, args.contract_size, args.spread_points, dict(best)))
        oos_records.append({
            "fold": i,
            "best_in_sample": best,
            "is_train_net": round(best_train_net, 2),
            "oos_net": r_test["net_profit"],
            "oos_profit_factor": r_test["profit_factor"],
            "oos_return_pct": r_test["return_pct"],
            "oos_win_rate_pct": r_test["win_rate_pct"],
            "oos_max_dd_pct": r_test["max_drawdown_pct"],
            "oos_stopouts": r_test["equity_stopouts"],
        })
        print(f"fold {i}: train pick {best} train_net={best_train_net:.2f} -> "
              f"OOS net={r_test['net_profit']:.2f} PF={r_test['profit_factor']}")

    profitable = [r for r in oos_records if r["oos_net"] > 0]
    print()
    print("=" * 70)
    print(f"out-of-sample folds profitable: {len(profitable)}/{len(oos_records)}")
    if len(profitable) < len(oos_records):
        print("VERDICT: NO robust parameterization found on this data.")
        print("Do NOT go live. Widening the search grid only fits more noise.")
    else:
        print("All OOS folds positive. Necessary, not sufficient: now test on")
        print(">=8-12 months of REAL TICK data in MT5, then demo 1-3 months.")

    print(json.dumps(oos_records, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
