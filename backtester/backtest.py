#!/usr/bin/env python3
"""
CLI runner for the MAHustler QuantEA v2.0 backtest engine.

Examples
--------
python3 backtest.py --synthetic --bars 20000 --seed 7
python3 backtest.py --csv EURUSD_M1.csv --balance 10000 --base-lot 0.10
python3 backtest.py --synthetic --bars 50000 --grid-mode buy --basket-tp 30

Input CSVs must have open, high, low, close columns (time optional).
MT5 exports ("Copy time,open,high,low,close") and semicolon-delimited files
are auto-detected.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quant_grid import GridEAConfig, QuantGridEngine, load_csv
from synthetic import synthetic_bars


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="MAHustler QuantEA v2.0 backtester (reference implementation)")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--synthetic", action="store_true", help="use built-in regime-switching synthetic data")
    src.add_argument("--csv", metavar="PATH", help="OHLC csv with open,high,low,close columns")

    p.add_argument("--bars", type=int, default=20000, help="synthetic bars to generate (default 20000)")
    p.add_argument("--seed", type=int, default=7, help="synthetic RNG seed")
    p.add_argument("--start-price", type=float, default=1.0850)

    p.add_argument("--balance", type=float, default=10_000.0)
    p.add_argument("--grid-mode", choices=["buy", "sell", "both"], default="both")
    p.add_argument("--step-points", type=int, default=150)
    p.add_argument("--levels", type=int, default=8)
    p.add_argument("--base-lot", type=float, default=0.10)
    p.add_argument("--lot-mode", choices=["fixed", "multiplier", "additive"], default="multiplier")
    p.add_argument("--lot-multiplier", type=float, default=1.30)
    p.add_argument("--max-lot", type=float, default=2.0)
    p.add_argument("--max-total-lots", type=float, default=20.0)
    p.add_argument("--basket-tp", type=float, default=30.0, help="basket take-profit (currency, 0=off)")
    p.add_argument("--basket-tp-points", type=int, default=0)
    p.add_argument("--trail-start", type=float, default=20.0)
    p.add_argument("--trail-giveback", type=float, default=10.0)
    p.add_argument("--no-trailing", action="store_true")
    p.add_argument("--no-hedging", action="store_true")
    p.add_argument("--hedge-trigger", type=float, default=100.0)
    p.add_argument("--hedge-close-loss", type=float, default=5.0)
    p.add_argument("--no-top-up", action="store_true")
    p.add_argument("--no-equity-stopout", action="store_true")
    p.add_argument("--equity-stopout-pct", type=float, default=25.0)
    p.add_argument("--trend-filter", action="store_true", help="only trade grids aligned with fast/slow EMA trend")
    p.add_argument("--trend-fast", type=int, default=20)
    p.add_argument("--trend-slow", type=int, default=50)
    p.add_argument("--atr-step", action="store_true", help="grid step scales with ATR (max(fixed step, ATR x mult))")
    p.add_argument("--atr-period", type=int, default=14)
    p.add_argument("--atr-mult", type=float, default=0.4)
    p.add_argument("--spread-points", type=float, default=8.0)
    p.add_argument("--point", type=float, default=0.00001)
    p.add_argument("--contract-size", type=float, default=100_000.0)

    p.add_argument("--equity-csv", metavar="PATH", help="write bar-by-bar equity curve to csv")
    p.add_argument("--json", metavar="PATH", help="write metrics json to file")
    return p


def main() -> int:
    args = build_parser().parse_args()

    if args.synthetic:
        bars = synthetic_bars(args.bars, seed=args.seed, start_price=args.start_price)
    else:
        bars = load_csv(args.csv)

    cfg = GridEAConfig(
        grid_step_points=args.step_points,
        max_grid_levels=args.levels,
        grid_mode=args.grid_mode,
        base_lot=args.base_lot,
        lot_mode=args.lot_mode,
        lot_multiplier=args.lot_multiplier,
        max_lot=args.max_lot,
        max_total_lots=args.max_total_lots,
        basket_tp_money=args.basket_tp,
        basket_tp_points=args.basket_tp_points,
        use_trailing=not args.no_trailing,
        trail_start_money=args.trail_start,
        trail_giveback_money=args.trail_giveback,
        use_hedging=not args.no_hedging,
        hedge_trigger_money=args.hedge_trigger,
        hedge_close_loss_money=args.hedge_close_loss,
        top_up_hedge=not args.no_top_up,
        use_equity_stopout=not args.no_equity_stopout,
        equity_stopout_pct=args.equity_stopout_pct,
        use_trend_filter=args.trend_filter,
        trend_fast=args.trend_fast,
        trend_slow=args.trend_slow,
        use_atr_step=args.atr_step,
        atr_period=args.atr_period,
        atr_step_multiplier=args.atr_mult,
        point=args.point,
        contract_size=args.contract_size,
        spread_points=args.spread_points,
        initial_balance=args.balance,
    )

    engine = QuantGridEngine(cfg)
    for bar in bars:
        engine.on_bar(bar)

    result = engine.result()
    result["bars"] = len(bars)
    print(json.dumps(result, indent=2))

    if args.equity_csv:
        engine.write_equity_csv(args.equity_csv)
        print(f"equity curve -> {args.equity_csv}", file=sys.stderr)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(result, f, indent=2)
        print(f"metrics -> {args.json}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
