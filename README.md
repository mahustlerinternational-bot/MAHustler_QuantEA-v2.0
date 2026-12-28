# MAHustler QuantEA v2.0

**High-frequency grid scalping Expert Advisor for MetaTrader 5** — grid entries,
basket take-profit, **auto-trailing once the basket is in profit**, and optional
reel-style hedging to hold equity through drawdowns. Ships with a Python
reference backtester so you can sanity-check the logic before MetaTrader ever
touches a live feed.

Inspired by the viral grid/hedging reels circulating on YouTube Shorts (e.g.
*"Make HUGE Money with Grid Hedging. #shorts"*, Boxxocode, July 2026), which
build an MT5 grid + hedging robot with the fxDreema visual builder. This
project implements the same strategy family as **native MQL5**, with the
extra auto-trailing exit the reels skip.

> ## ⚠️ READ THIS FIRST — RISK DISCLOSURE
>
> - **Grid + martingale-style lot growth destroys accounts.** That is the
>   defining risk of this strategy family, not a bug. Many small wins are paid
>   for by occasional very large losses.
> - Our own synthetic backtest (see [Evidence](#evidence-what-it-actually-does))
>   shows a **~74% win rate with a profit factor below 1.0** on this data —
>   the textbook grid-scalping profile. It is *not* free money.
> - **Nothing here guarantees profit.** Past performance — synthetic or real —
>   does not predict future results.
> - The shipped defaults are **AGGRESSIVE** (per project choice). Treat them as
>   a stress-test configuration, not as recommended settings.
> - **Use a demo account for weeks before risking real money.** Never trade
>   money you cannot afford to lose completely.
> - This is a software engineering project, **not financial advice**. You are
>   solely responsible for your trading decisions and for complying with the
>   laws and brokerage terms that apply to you.

---

## What it does

1. **Anchor entry** — opens a small anchor position once flat (per direction).
2. **Grid ladder** — as price moves against the basket by `GridStepPoints`,
   adds the next level (`MaxGridLevels` max, lots per `LotMode`:
   fixed / multiplier / additive).
3. **Basket take-profit** — the whole basket closes when aggregate floating
   P/L reaches `BasketTakeProfitMoney` (or `BasketTakeProfitPoints`).
4. **Auto-trailing once in profit** — when basket P/L reaches
   `TrailStartMoney`, a peak tracker arms (persisted in MT5 Global Variables,
   survives EA restarts). If P/L retraces `TrailGivebackMoney` from the peak,
   the basket is closed and the profit is locked. No tick-by-tick grid babysitting
   needed.
5. **Hedging (reel style)** — when basket floating loss reaches
   `HedgeTriggerMoney`, an opposing hedge is opened sized
   `HedgeLotMultiplier × grid lots` (topped up as the grid grows, capped by
   `MaxHedgeLots`). Hedges close when the basket recovers to within
   `HedgeCloseLossMoney` of breakeven, or when the basket closes.
6. **Safety rails** — equity stop-out (closes everything and HALTS, persists
   across restarts), `MaxTotalLots` exposure cap, spread filter, optional
   session time filter, per-direction grids (`Buy` / `Sell` / `Both`).

## Repository layout

```
MQL5/Experts/MAHustler_QuantEA/MAHustler_QuantEA.mq5   # the Expert Advisor
MQL5/Presets/MAHustler_QuantEA_Aggressive.set          # aggressive profile (tester-ready)
MQL5/Presets/MAHustler_QuantEA_Survival.set            # robustness-first profile
MQL5/Presets/MAHustler_QuantEA_Gold.set                # XAUUSD/Gold M1 volatility-aligned profile
MQL5/Presets/MAHustler_QuantEA_Gold_D1.set              # XAUUSD/Gold D1 grid (EXPERIMENTAL)
backtester/quant_grid.py                                # reference engine (stdlib only)
backtester/synthetic.py                                 # regime-switching synthetic data
backtester/backtest.py                                  # CLI runner
backtester/test_quant_grid.py                           # 16 unit tests
backtester/walkforward.py                               # walk-forward validator (train/test splits)
```

## Quick start — MetaTrader 5

1. Copy `MQL5/Experts/MAHustler_QuantEA/MAHustler_QuantEA.mq5` into your
   terminal's `MQL5\Experts\` folder
   (e.g. `File → Open Data Folder → MQL5\Experts`).
2. Open it in **MetaEditor** (`F4` from MT5) and press **F7** to compile.
   It is written for current MT5 builds and uses `input group` syntax.
3. Attach the EA to an **M1/M5 chart** (or any timeframe the EA is on — grid
   logic is tick-driven, timeframe only affects visuals).
4. Enable **Algo Trading** in the toolbar, and allow the EA to trade.
5. For `GridMode = Both` and for hedging to make sense, your account must be a
   **hedging-mode** account (`ACCOUNT_MARGIN_MODE_RETAIL_HEDGING`). On netting
   accounts the EA warns, runs grid-only, and disables hedges.
6. Install on a small demo account first. Watch the chart panel and
   `Experts`/`Journal` tabs for `QEA:` log lines.

### Resetting an equity stop-out halt

If the equity stop-out fires, the EA closes everything and writes a halt flag
(persisted in MT5 Global Variables). New entries stay blocked across restarts.
To clear it, set **`InpResetHaltOnInit = true`**, restart the EA, then set it
back to false.

## Using the shipped `.set` presets

Two ready-to-load parameter presets live in [`MQL5/Presets/`](MQL5/Presets/).
They contain exactly the EA's 39 inputs and nothing that doesn't exist, so they
load cleanly on any current MT5 build.

| File | Purpose | Key settings |
|---|---|---|
| `MAHustler_QuantEA_Aggressive.set` | The aggressive profile, tuned for Strategy Tester runs (spread filter **off**, halt auto-reset) | 0.10 lot anchor, ×1.30 multiplier, 8 levels, step 150, TP $30, trail $20/$10, hedge at $100, 25% equity stop-out |
| `MAHustler_QuantEA_Survival.set` | Robustness-first profile (still not a profit promise) | 0.01 lot fixed, 6 levels, step 300, TP $15, trail $10/$5, hedge at $50, 15% equity stop-out |
| `MAHustler_QuantEA_Gold.set` | XAUUSD/Gold M1: trend-aligned, ATR-scaled spacing, additive lots | trend filter H1 EMA 20/50 ON, ATR(14) H1 × 0.4 step (floor $5), additive 0.03 lots, 6 levels, cap 2.0 lots, TP $20, trail $12/$6, hedge at $80, 20% equity stop-out |
| `MAHustler_QuantEA_Gold_D1.set` | **EXPERIMENTAL** — the reel's actual D1 context, not M1 scalping | D1 ATR(14) × 0.8 step (floor $15), D1 trend filter, additive 0.05 lots, 6 levels, TP $60, trail $40/$20, 20% equity stop-out. Unvalidated. Test on demo only. |

Both presets set `InpMaxSpreadPoints=0` (filter disabled) — the tester often
generates wider-than-live spreads, and a spread filter is the #1 reason this EA
appears to "do nothing" there. Enable a real filter for live trading.

To load: copy the `.set` file to your terminal's `MQL5\Presets\` folder
(File → Open Data Folder), open Strategy Tester → **Inputs** tab → **Load...**,
pick the file, then run the test. If your build only shows a plain parameter
list, copy the values over manually — the files are plain `key=value` text.
Enum values are stored as integers (`InpGridMode`: 0=BuyOnly, 1=SellOnly,
2=Both; `InpLotMode`: 0=Fixed, 1=Multiplier, 2=Additive).

## Troubleshooting: EA places no trades in the Strategy Tester

Work down this list in order — with `InpDiagnostics=true` the EA prints its own
startup line (`QEA diag: symbol=... spread_now=... filling=... margin_mode=...`)
to the **Experts** tab, which answers most of these questions directly:

1. **Did it compile?** MetaEditor → F7. Look for `0 error(s)`. If you see
   `unexpected token 'group'`, your terminal is too old for `input group` —
   update MT5, or ask and we will ship a build without them. A chart with no
   "smiley face" EA icon is not running at all.
2. **Read the Experts tab.** A line `QEA: entries blocked - spread ...` means
   exactly that: the tester's simulated spread exceeds `InpMaxSpreadPoints`
   (30 by default). Set it to **0** (both presets do) or run on a
   tighter-spread symbol. A `... outside time filter` line means the session
   window excludes the test period. A `... halt is latched` line means a
   previous stop-out persisted; set `InpResetHaltOnInit=true` once.
3. **No history, no ticks.** Strategy Tester → pick `Every tick based on real
   ticks` (best) or at least `1 minute OHLC`; in MetaTrader go to
   Tools → History Center (F2), download the symbol's history, and make sure
   the date range contains **trading days** (a range over weekends only = zero
   ticks = zero trades).
4. **Netting account.** If the tester uses a netting/exchange account, a Buy
   grid and a Sell grid net each other out. Use a hedging account, or set
   `InpGridMode=0` (Buy only) / `1` (Sell only).
5. **Margin rejection.** With the aggressive preset, baskets can grow past
   $10k+ of margin. Use a tester deposit **≥ $10,000** and leverage ≥ 1:100,
   or the fill errors out with retcode `10019` (no money) and the EA journals
   it on the Experts tab.
6. **Filling mode mismatch.** Brokers/testers sometimes reject the filling
   chosen by default (retcode `10030`). The EA now auto-detects the symbol's
   filling mode and walks FOK → IOC → RETURN on rejection; check the Experts
   tab for `order filled after filling-mode fallback` or the final retcode it
   logs.
7. **Wrong symbol/hours.** Test on liquid majors (EURUSD) with a range covering
   normal London/NY hours; thin symbols in the tester have wide simulated
   spreads and stall out-of-session ticks.

If it still doesn't trade after all this, paste the Experts-tab lines from the
run — they will pinpoint the blocker.

## Quick start — Python backtester

Stdlib only. No `pip install` required (Python ≥ 3.8).

```bash
cd backtester
python3 -m unittest test_quant_grid -v          # 12 tests, all passing
python3 backtest.py --synthetic --bars 30000 --seed 7
```

Feed real history (CSV with `open,high,low,close` columns — MT5 exports and
semicolon-delimited files are auto-detected):

```bash
python3 backtest.py --csv EURUSD_M1.csv --balance 10000 --base-lot 0.10
python3 backtest.py --csv EURUSD_M1.csv --equity-csv equity.csv --json metrics.json
```

Useful flags: `--grid-mode buy|sell|both`, `--step-points`, `--levels`,
`--lot-mode fixed|multiplier|additive`, `--basket-tp`, `--trail-start`,
`--trail-giveback`, `--no-hedging`, `--no-equity-stopout`, `--spread-points`.

## Optimizing for Gold (XAUUSD)

This is the section your tester report forced into existence. The November 2026
XAUUSDm M1 real-tick run of the aggressive preset ended:

- **Net −$3,721 (−37.2%), Profit Factor 0.77, Sharpe −5.00**
- Long trades: 313, **90.1% won** · Short trades: 44, **22.7% won**
- Average win $42.33 vs average loss $247.40 → you need ~85.4% win rate just to
  break even; you got 81.8%
- Peak-to-trough balance drawdown 66.34% (leverage 1:2000)

Gold's defining traits for this strategy family: multi-thousand-dollar trends,
violent two-way ranges, and average true range swings that make a fixed $1.50
grid step get raided constantly. The fixes are structural, not magic numbers:

1. **Trend filter** (`InpUseTrendFilter=true`, H1 EMA 20/50). Only open grids —
   and only *add* grid levels — in the direction of the higher-timeframe trend.
   The report above is exactly this lesson: the long side won 90% of the time;
   the short ladder was a donation. In an established uptrend, short anchors
   and short grid adds are simply not opened; exits (TP/trail/stop-out/hedges)
   are never blocked.
2. **ATR-scaled grid step** (`InpUseATRStep=true`, H1 ATR(14) × 0.4, floor
   $5.00). Spacing breathes with volatility instead of being steamrolled by it.
3. **Additive, tiny lots** (0.03 + 0.03/level, cap 0.15, total ≤ 2.0 lots).
   At XAUUSD contract 100 oz, 0.03 lots ≈ $3 P/L per $1 move — sized so an
   8-level ladder cannot hurt you like the 0.10-lot ×1.30 multiplier did.
4. **Tighter rails**: 6 levels, 20% equity stop-out, additive-only sizing.

Load [`MQL5/Presets/MAHustler_QuantEA_Gold.set`](MQL5/Presets/MAHustler_QuantEA_Gold.set)
the same way as the other presets.

**The brutally honest part.** No gold configuration has produced profits in our
testing. On synthetic gold-like data (start $2400, point 0.01, contract 100,
30k bars), both the unfiltered config (PF 0.80–0.95 across seeds) and the
trend+ATR config (PF 0.38–0.64) lose — the synthetic regime mix has no durable
trend to exploit, and the trend filter just kept us out of good chop. The one
real dataset you have (Nov 2026) favored trend alignment, but a single month is
not a statistical basis for anything; shipping the gold preset with the filter
ON encodes that one observation, nothing more.

Why the trend filter might *still* be right for real gold — but must be proven,
not assumed:

- Your tester result is one month of one symbol. Extend to **≥ 6–12 months of
  XAUUSDm** and other symbols before believing anything.
- Run A/B: Gold preset with `InpUseTrendFilter=true` vs `=false` on the same
  history. If filter-off wins, turn it off. If filter-on wins consistently,
  keep it. Either decision is legitimate; "the filter feels right" is not.
- Then forward-test on demo ≥ 1–3 months at micro size.

**Do not treat the gold preset — or any preset — as "optimized for profit." It
is optimized for *survivability on a volatile, trending instrument*. Whether it
can be profitable depends entirely on what the extended backtest and the demo
forward test show you. If those come back negative, the correct configuration
for you is zero lots.**

## Walk-forward validation — the honest way to "optimize"

`backtester/walkforward.py` grid-searches a small parameter space on rolling
folds: it optimizes on past bars, then tests the winner on the *next unseen*
bars. In-sample winners that collapse out-of-sample are noise, and repeated
across folds, that collapse is the answer you should expect.

```bash
cd backtester
python3 walkforward.py --synthetic --bars 24000 --seed 7
python3 walkforward.py --csv XAUUSDm_M1_20250801_20261130.csv --folds 4 --point 0.01 --contract-size 100 --spread-points 30
```

Reference run on synthetic gold-like data (this is reproducible, not cherry-picked):

```
fold 1: train pick {800 pts, 4 lvl, additive} train_net=+3982 -> OOS net=-34, PF 0.995
fold 2: train pick {800 pts, 6 lvl, additive} train_net=+4208 -> OOS net=-952, PF 0.917
fold 3: train pick {500 pts, 6 lvl, fixed}    train_net=+3338 -> OOS net=+953, PF 1.301
out-of-sample folds profitable: 1/3
VERDICT: NO robust parameterization found on this data.
```

The pattern — every in-sample champion loses or barely breaks out-of-sample —
is what "no edge here" looks like. It matches the MT5 real-tick results
(Aggressive PF 0.77; Gold PF 0.71). If your own walk-forward on real XAUUSD
history says otherwise, bring the report and we'll scrutinize it together;
until then the surviving question is not "which preset wins" but "is there a
preset at all" — and on current evidence, there is not.

**Rules for going further:** every candidate configuration must (1) survive
walk-forward on ≥ 8–12 months of real-tick data, (2) survive a Strategy Tester
"every tick" run on D1/H4 (the reel's real context — see Gold_D1 preset,
*experimental*), (3) forward-test green for 1–3 months on demo. If it fails
any of these, the correct live configuration is zero lots.

## Evidence: what it actually does

Synthetic regime-switching data, 30,000 one-minute bars (grind / trend / chop),
spread 8 points, starting balance **$10,000**, both-direction grid,
aggressive defaults:

| Seed | Final | Return | Max DD | Win rate | Profit factor | Stop-outs |
|------|-------|--------|--------|----------|---------------|-----------|
| 7    | $4,058 | −59.4% | 62.9%  | 73.7%    | 0.88          | 1         |
| 99   | $8,107 | −18.9% | 20.4%  | 72.4%    | 0.85          | 1         |
| 42   | $9,337 | −6.6%  | 14.1%  | 77.6%    | 0.96          | 1         |

(Reproduce with `python3 backtest.py --synthetic --bars 30000 --seed <n>`.)

**What this tells you:** the "aggressive reel" configuration bleeds slowly and
is periodically holed by trend regimes — exactly the failure mode grid social
media posts don't show you. The hedging rails soften *some* drawdowns but do
not remove the tail risk, because a hedge locks in the basket's cost of being
wrong. If you use this EA, tune it (wider step, no multiplier, tighter equity
stop-out, single direction aligned with a higher-timeframe trend) and
**validate on real tick data in the MT5 Strategy Tester** before going live.

Suggested less-hostile starting point (still high risk):
`InpLotMode=fixed`, `InpBaseLot=0.01`, `InpGridStepPoints=300`,
`InpMaxGridLevels=6`, `InpHedgeTriggerMoney=50`,
`InpEquityStopOutPct=15`, `InpBasketTPMoney=15`.

None of this is a promise. These numbers describe this synthetic series only.

## Input reference (aggressive defaults as shipped)

| Input | Default | Meaning |
|---|---|---|
| `InpMagic` | 20261228 | Magic number; hedge positions use *magic+1* |
| `InpCommentPrefix` | QEA | Order comment prefix |
| `InpGridMode` | `GRID_BOTH` | Buy / sell / both grids (both = hedging account) |
| `InpSlippagePoints` | 20 | Max deviation for executions |
| `InpVerboseLog` | true | Verbose journal logging |
| `InpDiagnostics` | true | Print startup diagnostics + entry-block reasons |
| `InpResetHaltOnInit` | false | Clear a latched equity stop-out halt on start |
| `InpGridStepPoints` | 150 | Grid spacing (points) |
| `InpMaxGridLevels` | 8 | Hard cap on levels incl. anchor |
| `InpInitialOrders` | 1 | Anchor positions per direction |
| `InpLotMode` | `LOT_MULTIPLIER` | fixed / multiplier / additive |
| `InpBaseLot` | 0.10 | Anchor lot |
| `InpLotMultiplier` | 1.30 | Lot growth per level |
| `InpLotAdditiveStep` | 0.05 | Additive increment per level |
| `InpMaxLot` | 2.00 | Per-position lot cap |
| `InpMaxTotalLots` | 20.0 | Total grid exposure cap (both directions) |
| `InpBasketTPMoney` | 30.00 | Close basket at this floating P/L (0=off) |
| `InpBasketTPPoints` | 0 | Alternative TP in points from avg price (0=off) |
| `InpUseTrailing` | true | **Auto-trailing once in profit** |
| `InpTrailStartMoney` | 20.00 | Arm trailing at this P/L |
| `InpTrailGivebackMoney` | 10.00 | Exit when P/L falls this far from peak |
| `InpUseHedging` | true | Opposite-direction hedge on deep loss |
| `InpHedgeTriggerMoney` | 100.00 | Loss that opens/tops-up the hedge |
| `InpHedgeCloseLossMoney` | 5.00 | Close hedge when basket within this of breakeven |
| `InpHedgeLotMultiplier` | 1.00 | Hedge lots = grid lots × this |
| `InpMaxHedgeLots` | 10.0 | Hedge lot cap per direction |
| `InpTopUpHedge` | true | Increase hedge as grid grows |
| `InpCloseHedgeOnBasket` | true | Close hedges when basket closes |
| `InpHedgeTakeProfitMoney` | 0 | Optional standalone hedge TP (0=off) |
| `InpUseEquityStopOut` | true | Close everything + halt at equity floor |
| `InpEquityStopOutPct` | 25.0 | Floor as % of balance drawdown |
| `InpEquityStopOutMoney` | 0.0 | Optional absolute floor (0=off) |
| `InpMaxSpreadPoints` | 30 | Spread filter for new entries |
| `InpUseTimeFilter` | false | Restrict entries to a session window |
| `InpUseATRStep` | false | Grid step = max(step pts, ATR × mult) |
| `InpATRTimeframe` / `InpATRPeriod` / `InpATRStepMultiplier` | H1 / 14 / 0.4 | ATR scaling parameters |
| `InpUseTrendFilter` | false | Only trade grids aligned with H1/D1 trend |
| `InpTrendTimeframe` / `InpTrendFastPeriod` / `InpTrendSlowPeriod` | H1 / 20 / 50 | Trend filter EMAs |

## How it works internally (MQL5)

- **Stateless basket accounting** — every tick re-derives basket stats
  (count, volume-weighted avg price, extreme open price, floating P/L incl.
  swap/commission) directly from open positions. Restarting the EA mid-basket
  loses nothing except the trailing peak, which is persisted in MT5 Global
  Variables (`QEA_<symbol>_PK_BUY/SELL`) along with the halt flag
  (`QEA_<symbol>_HALT`).
- **Hedging account detection** — `ACCOUNT_MARGIN_MODE_RETAIL_HEDGING`; on
  netting accounts, `Both` grids and hedges are disabled with a warning.
- **No SL/TP on orders** — exits are basket-level (TP / trailing), managed in
  code; per-position SL/TP would cut the ladder asymmetrically.
- **Grid add rule** — BUY adds when bid ≤ (lowest buy open) − step; SELL adds
  when ask ≥ (highest sell open) + step. Intrabar execution model is mirrored
  in the Python engine via bar high/low triggers.
- **Equity stop-out** — worst-case intrabar equity is checked first every tick;
  breach closes **all** grid and hedge positions and halts the EA until
  `InpResetHaltOnInit=true`.

## Validation record

- Python reference engine: **12/12 unit tests pass**
  (grid spacing, lot ladder, basket TP, trailing arm/giveback, hedge
  trigger/close, equity stop-out, determinism, smoke).
- End-to-end synthetic runs: see Evidence table above; outputs reproducible via
  the commands shown.
- The `.mq5` file has been carefully reviewed and is ASCII-clean, but it has
  **not been compiled inside MetaEditor in this environment** (no MT5 toolchain
  available). Compile with F7 and test in the Strategy Tester before any live
  use. If compilation warnings/errors appear on your terminal build, please
  open an issue with the exact Experts-tab text.

## License & attribution

Code in this repository: [MIT](LICENSE). "MetaTrader", "MT5", "fxDreema" are
trademarks of their respective owners. The referenced shorts are educational
content by Boxxocode; nothing here is endorsed by, or affiliated with, that
channel or any broker linked in its description. No profit claims are made or
implied. Not financial advice; not an offer or solicitation to trade.
