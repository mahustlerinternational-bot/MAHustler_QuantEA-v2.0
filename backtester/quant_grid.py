"""
MAHustler QuantEA v2.0 - reference backtest engine.

This module mirrors the MQL5 Expert Advisor (MQL5/Experts/MAHustler_QuantEA/
MAHustler_QuantEA.mq5) so the grid + hedge + basket trailing logic can be
validated in Python without MetaEditor. It is intentionally stdlib-only.

Modeling notes / honesty box
----------------------------
* Decisions are made on bar closes; grid levels trigger intrabar at the
  trigger price (using bar high/low), which is the closest you can get to
  tick-by-tick behavior with OHLC data.
* Simulated spread is applied symmetrically around the close. Swap and
  commission are ignored (typical for short-horizon scalping models, but it
  biases results *upwards* - do not treat output as expected live P/L).
* MetaTrader's Strategy Tester with real ticks is the only authoritative
  way to evaluate the EA. This engine exists to sanity-check logic and
  compare configurations, not to promise returns.

Grid + martingale lot growth can blow up accounts. Backtests on synthetic
or historical data do not predict live results. Not financial advice.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional

# ----------------------------------------------------------------- config

@dataclass
class GridEAConfig:
    # grid
    grid_step_points: int = 150
    max_grid_levels: int = 8
    grid_mode: str = "both"  # buy | sell | both
    grid_step_price: float = 0.0  # filled by from_symbol() or user; wins over points if > 0

    # lots
    base_lot: float = 0.10
    lot_mode: str = "multiplier"  # fixed | multiplier | additive
    lot_multiplier: float = 1.30
    lot_additive: float = 0.05
    max_lot: float = 2.0
    max_total_lots: float = 20.0

    # basket TP
    basket_tp_money: float = 30.0
    basket_tp_points: int = 0

    # trailing
    use_trailing: bool = True
    trail_start_money: float = 20.0
    trail_giveback_money: float = 10.0

    # hedging
    use_hedging: bool = True
    hedge_trigger_money: float = 100.0
    hedge_close_loss_money: float = 5.0
    hedge_lot_multiplier: float = 1.0
    max_hedge_lots: float = 10.0
    top_up_hedge: bool = True
    close_hedge_on_basket: bool = True
    hedge_take_profit_money: float = 0.0

    # safety
    use_equity_stopout: bool = True
    equity_stopout_pct: float = 25.0
    equity_stopout_money: float = 0.0

    # trend filter (approx: EMAs computed on the loaded/synthetic bar series;
    # the EA uses InpTrendTimeframe, so MT5 tests differ - see README)
    use_trend_filter: bool = False
    trend_fast: int = 20
    trend_slow: int = 50

    # ATR-scaled grid step
    use_atr_step: bool = False
    atr_period: int = 14
    atr_step_multiplier: float = 0.4

    # instrument / account model
    point: float = 0.00001           # 5-digit forex
    contract_size: float = 100_000.0  # 1 lot = 100k units of base currency
    spread_points: float = 8.0       # simulated spread, applied per side half
    initial_balance: float = 10_000.0

    def step_price(self) -> float:
        if self.grid_step_price > 0:
            return self.grid_step_price
        return self.grid_step_points * self.point


# ----------------------------------------------------------------- model

@dataclass
class Position:
    ticket: int
    side: str          # 'buy' | 'sell'
    lots: float
    open_price: float
    is_hedge: bool = False

    def floating(self, bid: float, ask: float, cfg: GridEAConfig) -> float:
        if self.side == "buy":
            delta = bid - self.open_price
        else:
            delta = self.open_price - ask
        return delta * self.lots * cfg.contract_size

    def floating_at(self, price: float, side_sign: int, cfg: GridEAConfig) -> float:
        delta = (price - self.open_price) * (1 if self.side == "buy" else -1)
        return delta * self.lots * cfg.contract_size


@dataclass
class BasketStats:
    count: int = 0
    total_lots: float = 0.0
    avg_price: float = 0.0
    extreme_price: float = 0.0
    profit_money: float = 0.0


class _EMATracker:
    """O(1) seeded exponential moving average."""

    def __init__(self, period: int):
        if period < 1:
            period = 1
        self.period = period
        self._seed: List[float] = []
        self.value: Optional[float] = None

    def update(self, x: float) -> Optional[float]:
        if self.value is None:
            self._seed.append(x)
            if len(self._seed) >= self.period:
                self.value = sum(self._seed[-self.period:]) / self.period
                self._seed = []
            return self.value
        k = 2.0 / (self.period + 1)
        self.value = (x - self.value) * k + self.value
        return self.value


class _RollingMean:
    """O(1) rolling mean of the last `period` values."""

    def __init__(self, period: int):
        if period < 1:
            period = 1
        self.period = period
        self._window: List[float] = []
        self._sum = 0.0

    def update(self, x: float) -> Optional[float]:
        self._window.append(x)
        self._sum += x
        if len(self._window) > self.period:
            self._sum -= self._window.pop(0)
        if len(self._window) < self.period:
            return None
        return self._sum / self.period


@dataclass
class CloseEvent:
    kind: str          # 'grid_basket' | 'hedge' | 'all'
    side: str
    lots: float
    profit: float
    reason: str


# ----------------------------------------------------------------- engine

class QuantGridEngine:
    """Event-driven engine; one 'bar' = (open, high, low, close)."""

    def __init__(self, cfg: GridEAConfig):
        self.cfg = cfg
        self.balance = cfg.initial_balance
        self.equity_peak = cfg.initial_balance
        self.max_drawdown_money = 0.0
        self.max_drawdown_pct = 0.0

        self.positions: List[Position] = []
        self._ticket = 0

        self.peak_profit: Dict[str, float] = {"buy": 0.0, "sell": 0.0}
        self.halted = False
        self.stopout_events = 0

        self.close_events: List[CloseEvent] = []
        self.equity_curve: List[float] = []

        self._prev_close: Optional[float] = None
        self._ema_fast = _EMATracker(cfg.trend_fast) if cfg.use_trend_filter else None
        self._ema_slow = _EMATracker(cfg.trend_slow) if cfg.use_trend_filter else None
        self._atr_mean = _RollingMean(cfg.atr_period) if cfg.use_atr_step else None
        self._cur_atr: Optional[float] = None

    # ---------------------------------------------------------- helpers
    def _next_ticket(self) -> int:
        self._ticket += 1
        return self._ticket

    def _half_spread(self) -> float:
        return self.cfg.spread_points * self.cfg.point / 2.0

    def _bid_ask(self, price: float):
        hs = self._half_spread()
        return price - hs, price + hs  # bid, ask

    def _stats(self, side: str, is_hedge: bool, bid: float, ask: float) -> BasketStats:
        st = BasketStats()
        sel = [p for p in self.positions if p.side == side and p.is_hedge == is_hedge]
        if not sel:
            return st
        st.count = len(sel)
        st.total_lots = sum(p.lots for p in sel)
        st.avg_price = sum(p.lots * p.open_price for p in sel) / st.total_lots
        st.extreme_price = (min(p.open_price for p in sel)
                            if side == "buy" else max(p.open_price for p in sel))
        st.profit_money = sum(p.floating(bid, ask, self.cfg) for p in sel)
        return st

    def equity(self, bid: float, ask: float) -> float:
        return self.balance + sum(p.floating(bid, ask, self.cfg) for p in self.positions)

    def total_grid_lots(self) -> float:
        return sum(p.lots for p in self.positions if not p.is_hedge)

    def _norm_lots(self, lots: float) -> float:
        step = 0.01
        lots = math.floor(lots / step) * step
        return round(min(max(lots, step), self.cfg.max_lot), 2)

    def _level_lots(self, level: int) -> float:
        m = self.cfg
        if m.lot_mode == "fixed":
            lots = m.base_lot
        elif m.lot_mode == "multiplier":
            lots = m.base_lot * (m.lot_multiplier ** level)
        elif m.lot_mode == "additive":
            lots = m.base_lot + m.lot_additive * level
        else:
            raise ValueError(f"unknown lot_mode: {m.lot_mode}")
        return self._norm_lots(lots)

    def _open(self, side: str, lots: float, price: float, is_hedge: bool) -> bool:
        lots = self._norm_lots(lots)
        if not is_hedge and self.total_grid_lots() + lots > self.cfg.max_total_lots:
            return False
        hs = self._half_spread()
        fill = price + hs if side == "buy" else price - hs
        self.positions.append(Position(self._next_ticket(), side, lots, fill, is_hedge))
        return True

    def _close_side(self, side: str, is_hedge: bool, price: float, reason: str) -> float:
        hs = self._half_spread()
        close_px = price - hs if side == "buy" else price + hs
        pnl = 0.0
        remaining = []
        closed_lots = 0.0
        for p in self.positions:
            if p.side == side and p.is_hedge == is_hedge:
                delta = (close_px - p.open_price) if side == "buy" else (p.open_price - close_px)
                pnl += delta * p.lots * self.cfg.contract_size
                closed_lots += p.lots
            else:
                remaining.append(p)
        self.positions = remaining
        if closed_lots <= 0.0:
            return 0.0
        self.balance += pnl
        self.close_events.append(CloseEvent(
            "hedge" if is_hedge else "grid_basket", side, closed_lots, pnl, reason))
        return pnl

    def _close_all(self, price: float, reason: str) -> float:
        pnl = 0.0
        for side in ("buy", "sell"):
            for is_hedge in (False, True):
                if any(p.side == side and p.is_hedge == is_hedge for p in self.positions):
                    pnl += self._close_side(side, is_hedge, price, reason)
        return pnl

    def _equity_stopout_check(self, worst_equity: float) -> bool:
        if not self.cfg.use_equity_stopout:
            return False
        bal = self.balance
        pct_floor = bal * (1.0 - self.cfg.equity_stopout_pct / 100.0)
        breach_pct = self.cfg.equity_stopout_pct > 0 and worst_equity <= pct_floor
        breach_money = self.cfg.equity_stopout_money > 0 and worst_equity <= bal - self.cfg.equity_stopout_money
        if breach_pct or breach_money:
            return True
        return False

    def _trailing_update_close(self, side: str, st: BasketStats) -> Optional[str]:
        """Mirror of the EA's basket TP + auto-trailing block."""
        cfg = self.cfg
        eps = 1e-6
        # TP (money)
        if cfg.basket_tp_money > 0 and st.profit_money + eps >= cfg.basket_tp_money:
            return "basket TP"
        # trailing
        peak = self.peak_profit[side]
        if st.profit_money > peak:
            peak = st.profit_money
            self.peak_profit[side] = peak
        if cfg.use_trailing and peak >= cfg.trail_start_money:
            floor = peak - cfg.trail_giveback_money
            if st.profit_money <= floor + eps:
                return "trailing stop"
        return None

    # ----------------------------------------------------- indicators
    def _step_price(self) -> float:
        step = self.cfg.step_price()
        if self._cur_atr is not None and self._cur_atr > 0:
            step = max(step, self._cur_atr * self.cfg.atr_step_multiplier)
        return step

    def _trend_bias(self) -> int:
        if self._ema_fast is None:
            return 0
        fast, slow = self._ema_fast.value, self._ema_slow.value
        if fast is None or slow is None:
            return 0
        if fast > slow:
            return 1
        if fast < slow:
            return -1
        return 0

    def _trend_allows(self, side: str) -> bool:
        bias = self._trend_bias()
        if bias > 0 and side != "buy":
            return False
        if bias < 0 and side != "sell":
            return False
        return True

    # ---------------------------------------------------------- bar step
    def on_bar(self, bar) -> None:
        cfg = self.cfg
        o, h, l, c = bar.open, bar.high, bar.low, bar.close
        bid_c, ask_c = self._bid_ask(c)

        # indicator feeds (includes current bar - no lookahead beyond this bar)
        tr = h - l
        if self._prev_close is not None:
            tr = max(tr, abs(h - self._prev_close), abs(l - self._prev_close))
        if self._atr_mean is not None:
            self._cur_atr = self._atr_mean.update(tr)
        if self._ema_fast is not None:
            self._ema_fast.update(c)
            self._ema_slow.update(c)
        self._prev_close = c

        # worst-case equity inside the bar (for stop-out): adverse extreme
        worst_buy = self.balance + sum(
            ((l if p.side == "buy" else h) - p.open_price) * p.lots * cfg.contract_size
            * (1 if p.side == "buy" else -1) for p in self.positions)
        if not self.halted and self._equity_stopout_check(worst_buy):
            self._close_all(l if any(p.side == "buy" for p in self.positions) else h,
                            "equity stop-out")
            self.halted = True
            self.stopout_events += 1
            self.equity_curve.append(self.balance)
            return

        bid_l, ask_l = self._bid_ask(l)
        bid_h, ask_h = self._bid_ask(h)

        for side in self._sides():
            self._manage_grid(side, o, h, l, c)

        for side in self._sides():
            if cfg.use_hedging:
                self._manage_hedge(side, c, bid_c, ask_c)

        if not self.halted:
            self._try_anchor("buy", c)
            self._try_anchor("sell", c)

        eq = self.equity(bid_c, ask_c)
        self.equity_curve.append(eq)
        self.equity_peak = max(self.equity_peak, eq)
        dd = self.equity_peak - eq
        self.max_drawdown_money = max(self.max_drawdown_money, dd)
        if self.equity_peak > 0:
            self.max_drawdown_pct = max(self.max_drawdown_pct, 100.0 * dd / self.equity_peak)

    def _sides(self):
        m = self.cfg.grid_mode
        if m == "buy":
            return ["buy"]
        if m == "sell":
            return ["sell"]
        return ["buy", "sell"]

    def _manage_grid(self, side, o, h, l, c):
        cfg = self.cfg
        bid_c, ask_c = self._bid_ask(c)
        bid_l, ask_l = self._bid_ask(l)
        bid_h, ask_h = self._bid_ask(h)

        st = self._stats(side, False, bid_c, ask_c)
        if st.count == 0:
            self.peak_profit[side] = 0.0
            if cfg.close_hedge_on_basket:
                self._close_side(self._opp(side), True, c, "basket flat")
            return

        close_reason = self._trailing_update_close(side, st)
        if close_reason:
            self._close_side(side, False, c, close_reason)
            if cfg.close_hedge_on_basket:
                self._close_side(self._opp(side), True, c, "basket closed")
            self.peak_profit[side] = 0.0
            return

        # grid adds at intrabar trigger price (EA uses tick stream)
        if not self._trend_allows(side):     # no counter-trend ladder adds
            return
        if st.count >= cfg.max_grid_levels or self.halted:
            return
        step = self._step_price()
        if side == "buy":
            trigger = st.extreme_price - step
            # walk down level by level within the bar
            while st.count < cfg.max_grid_levels and bid_l <= trigger:
                self._open("buy", self._level_lots(st.count), trigger, False)
                st = self._stats(side, False, bid_c, ask_c)
                trigger = st.extreme_price - step
                if trigger <= 0:
                    break
        else:
            trigger = st.extreme_price + step
            while st.count < cfg.max_grid_levels and ask_h >= trigger:
                self._open("sell", self._level_lots(st.count), trigger, False)
                st = self._stats(side, False, bid_c, ask_c)
                trigger = st.extreme_price + step

    def _manage_hedge(self, grid_side, c, bid_c, ask_c):
        cfg = self.cfg
        hedge_side = self._opp(grid_side)
        grid = self._stats(grid_side, False, bid_c, ask_c)
        hedge = self._stats(hedge_side, True, bid_c, ask_c)

        if grid.count == 0:
            if cfg.close_hedge_on_basket and hedge.count > 0:
                self._close_side(hedge_side, True, c, "grid flat")
            return

        loss = -grid.profit_money

        close_hedge = False
        if cfg.hedge_close_loss_money > 0 and loss <= cfg.hedge_close_loss_money:
            close_hedge = True
        if cfg.hedge_take_profit_money > 0 and hedge.profit_money >= cfg.hedge_take_profit_money:
            close_hedge = True
        if close_hedge and hedge.count > 0:
            self._close_side(hedge_side, True, c, "hedge close condition")
            return

        if loss < cfg.hedge_trigger_money or self.halted:
            return

        target = min(self._norm_lots(grid.total_lots * cfg.hedge_lot_multiplier),
                     cfg.max_hedge_lots)
        if hedge.count == 0:
            self._open(hedge_side, target, c, True)
            return
        if cfg.top_up_hedge and hedge.total_lots + 0.01 <= target:
            self._open(hedge_side, target - hedge.total_lots, c, True)

    def _try_anchor(self, side, c):
        if self.halted:
            return
        if self.cfg.grid_mode != "both" and self.cfg.grid_mode != side:
            return
        if not self._trend_allows(side):
            return
        st = self._stats(side, False, *self._bid_ask(c))
        if st.count > 0:
            return
        self._open(side, self._level_lots(0), c, False)

    @staticmethod
    def _opp(side: str) -> str:
        return "sell" if side == "buy" else "buy"

    # ---------------------------------------------------------- report
    def result(self) -> dict:
        wins = [e for e in self.close_events if e.profit > 0]
        losses = [e for e in self.close_events if e.profit <= 0]
        gross_profit = sum(e.profit for e in wins)
        gross_loss = -sum(e.profit for e in losses)
        net = self.balance - self.cfg.initial_balance
        pf = (gross_profit / gross_loss) if gross_loss > 0 else (math.inf if gross_profit > 0 else 0.0)
        n = len(self.close_events)
        return {
            "initial_balance": self.cfg.initial_balance,
            "final_balance": round(self.balance, 2),
            "net_profit": round(net, 2),
            "return_pct": round(100.0 * net / self.cfg.initial_balance, 2),
            "max_drawdown_money": round(self.max_drawdown_money, 2),
            "max_drawdown_pct": round(self.max_drawdown_pct, 2),
            "close_events": n,
            "win_rate_pct": round(100.0 * len(wins) / n, 2) if n else 0.0,
            "profit_factor": (round(pf, 3) if math.isfinite(pf) else "inf"),
            "equity_stopouts": self.stopout_events,
            "halted": self.halted,
        }

    def write_equity_csv(self, path: str) -> None:
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["bar", "equity"])
            for i, eq in enumerate(self.equity_curve):
                w.writerow([i, round(eq, 2)])


# ----------------------------------------------------------------- data io

@dataclass
class Bar:
    time: str
    open: float
    high: float
    low: float
    close: float


def load_csv(path: str) -> List[Bar]:
    """Load OHLC CSV. Accepts comma/semicolon/tab delimiters and MT5 exports."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = max([",", ";", "\t"], key=sample.count)
        rows = list(csv.DictReader(f, delimiter=delim))
    if not rows:
        raise ValueError("empty CSV")

    def col(name_options):
        lower = {k.lower().strip(): k for k in rows[0].keys()}
        for opt in name_options:
            if opt in lower:
                return lower[opt]
        return None

    c_open, c_high, c_low, c_close = (col(["open"]), col(["high"]), col(["low"]), col(["close"]))
    c_time = col(["time", "date", "datetime", "timestamp"])
    if not all([c_open, c_high, c_low, c_close]):
        raise ValueError("CSV must contain open, high, low, close columns")

    bars = []
    for r in rows:
        bars.append(Bar(
            time=(r[c_time] if c_time else ""),
            open=float(r[c_open]), high=float(r[c_high]),
            low=float(r[c_low]), close=float(r[c_close]),
        ))
    return bars
