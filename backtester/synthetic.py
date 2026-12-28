"""
Synthetic market data for the MAHustler QuantEA backtester.

Regime-switching geometric brownian motion with volatility clustering.
This exists so the engine can be exercised without a data vendor or a
broker export. It is NOT a market simulator of record - use MT5 Strategy
Tester with real ticks for decisions.
"""

from __future__ import annotations

import math
import random
from typing import List

from quant_grid import Bar


def synthetic_bars(n_bars: int = 20000, seed: int = 7, start_price: float = 1.0850,
                   timeframe_minutes: int = 1) -> List[Bar]:
    """
    Generate a regime-switching series:
      - low-vol drift regime (grindy, good for grid scalping)
      - high-vol trend regime (where grids get hurt)
      - chop/mean-reversion regime
    Timestamps are synthetic ISO strings, not real session times.
    """
    rng = random.Random(seed)

    # regime params: (mu per bar, sigma per bar, mean-reversion strength)
    regimes = [
        ("grind", 0.0000002, 0.00045, 0.02),
        ("trend", 0.0000012, 0.00120, 0.00),
        ("chop", 0.0000000, 0.00080, 0.08),
    ]
    regime_id = 0
    bars_left = 0

    price = start_price
    bars: List[Bar] = []
    ts = 0
    for i in range(n_bars):
        if bars_left <= 0:
            regime_id = rng.choices([0, 1, 2], weights=[0.45, 0.25, 0.30])[0]
            bars_left = rng.randint(200, 1200)
        name, mu, sigma, mr = regimes[regime_id]
        bars_left -= 1

        shock = rng.gauss(0.0, sigma)
        # mild mean reversion toward a slow anchor keeps long runs bounded
        anchor_pull = mr * math.log(start_price / price) if price > 0 else 0.0
        ret = mu + anchor_pull + shock

        open_px = price
        close_px = max(price * (1.0 + ret), start_price * 0.5)
        hi = max(open_px, close_px) * (1.0 + abs(rng.gauss(0.0, sigma * 0.35)))
        lo = min(open_px, close_px) * (1.0 - abs(rng.gauss(0.0, sigma * 0.35)))

        ts += timeframe_minutes * 60
        bars.append(Bar(time=str(ts), open=open_px, high=hi, low=lo, close=close_px))
        price = close_px
    return bars
