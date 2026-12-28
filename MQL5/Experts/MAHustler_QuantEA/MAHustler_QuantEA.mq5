//+------------------------------------------------------------------+
//|                                              MAHustler_QuantEA.mq5 |
//|                        MAHustler QuantEA v2.0                      |
//|        Grid Scalping EA with Hedging & Auto-Trailing-on-Profit     |
//+------------------------------------------------------------------+
//| STRATEGY SUMMARY                                                   |
//| 1. Opens an anchor position, then adds grid levels as price moves  |
//|    against the basket (spacing = GridStepPoints, lot multiplier =  |
//|    LotMultiplier, up to MaxGridLevels).                             |
//| 2. Closes the WHOLE basket when basket profit reaches              |
//|    BasketTakeProfitMoney (or BasketTakeProfitPoints).               |
//| 3. AUTO-TRAILING: once basket profit >= TrailStartProfitMoney the  |
//|    trailing engine arms. If profit retraces from its peak by more  |
//|    than TrailGivebackMoney the basket is closed and profit locked. |
//| 4. HEDGING (reel style): when basket floating loss reaches         |
//|    HedgeTriggerMoney an opposite-direction hedge sized             |
//|    HedgeLotMultiplier x grid lots is opened (and topped up as the  |
//|    grid grows). Hedges close when the basket recovers past         |
//|    HedgeCloseLossMoney, or when the basket closes.                 |
//| 5. SAFETY: equity stop-out (money and/or percent of balance),      |
//|    max total exposure cap, spread filter, time filter.             |
//|                                                                   |
//| *** RISK WARNING ************************************************* |
//| Grid and martingale-style lot growth can and DO blow up trading   |
//| accounts. The shipped defaults are AGGRESSIVE (like the viral     |
//| short that inspired this EA). They are NOT a recommendation.       |
//| Use a demo account first. Never trade money you cannot afford to  |
//| lose. There is NO guarantee of profit. Past performance is not    |
//| indicative of future results. This is a learning/engineering      |
//| project, not financial advice.                                    |
//+------------------------------------------------------------------+
#property copyright "MAHustler International"
#property link      "https://github.com/mahustlerinternational-bot/MAHustler_QuantEA-v2.0"
#property version   "2.00"
#property description "High frequency grid scalping EA: grid entries, basket take-profit,"
#property description "auto-trailing once in profit, optional hedging, equity stop-out."

#include <Trade\Trade.mqh>

//+------------------------------------------------------------------+
//| Inputs                                                            |
//+------------------------------------------------------------------+
enum ENUM_GRID_MODE
{
   GRID_BUY_ONLY = 0,   // Buy grid only
   GRID_SELL_ONLY = 1,  // Sell grid only
   GRID_BOTH      = 2   // Buy and sell grids (hedging account only)
};

enum ENUM_LOT_MODE
{
   LOT_FIXED      = 0,  // Same lot every level
   LOT_MULTIPLIER = 1,  // Lot x LotMultiplier per level
   LOT_ADDITIVE   = 2   // Lot + LotAdditiveStep per level
};

//--- General -------------------------------------------------------
input group "=== General ==="
input long     InpMagic              = 20261228;       // Magic number (hedge positions use magic+1)
input string   InpCommentPrefix      = "QEA";           // Order comment prefix
input ENUM_GRID_MODE InpGridMode     = GRID_BOTH;       // Grid direction
input int      InpSlippagePoints     = 20;              // Max slippage / deviation (points)
input bool     InpVerboseLog         = true;            // Detailed journal logging
input bool     InpDiagnostics        = true;            // Log startup diagnostics + reasons entries are blocked
input bool     InpResetHaltOnInit    = false;           // Reset equity stop-out halt on (re)start

//--- Grid -----------------------------------------------------------
input group "=== Grid ==="
input int      InpGridStepPoints     = 150;             // Grid step between levels (points) - minimum floor
input int      InpMaxGridLevels      = 8;               // Max grid levels per direction (incl. anchor)
input int      InpInitialOrders      = 1;               // Anchor positions to open at start
input bool     InpUseATRStep         = false;           // Scale grid step to volatility (ATR), gold-friendly
input ENUM_TIMEFRAMES InpATRTimeframe = PERIOD_H1;      // ... ATR timeframe
input int      InpATRPeriod          = 14;              // ... ATR period
input double   InpATRStepMultiplier  = 0.4;             // ... effective step = max(step points, ATR x this)

//--- Lot sizing -----------------------------------------------------
input group "=== Lot sizing ==="
input ENUM_LOT_MODE InpLotMode       = LOT_MULTIPLIER;  // Lot progression mode
input double   InpBaseLot            = 0.10;            // Base (anchor) lot
input double   InpLotMultiplier      = 1.30;            // Lot multiplier per level
input double   InpLotAdditiveStep    = 0.05;            // Lot additive step per level
input double   InpMaxLot             = 2.00;            // Max lot per grid position
input double   InpMaxTotalLots       = 20.0;            // Max total lots (grid, both directions)

//--- Basket take profit & AUTO-TRAILING -----------------------------
input group "=== Basket TP & Auto-Trailing ==="
input double   InpBasketTPMoney      = 30.0;            // Basket take-profit (account currency, 0 = off)
input int      InpBasketTPPoints     = 0;               // Basket take-profit in points from avg price (0 = off)
input bool     InpUseTrailing        = true;            // Enable auto-trailing once in profit
input double   InpTrailStartMoney    = 20.0;            // Arm trailing when basket profit reaches this (currency)
input double   InpTrailGivebackMoney = 10.0;            // Close basket if profit falls this far from peak (currency)
input bool     InpResetPeakOnBasket  = true;            // Reset peak-profit tracker when basket fully closes

//--- Hedging --------------------------------------------------------
input group "=== Hedging ==="
input bool     InpUseHedging         = true;            // Open opposite hedge when deep in loss
input double   InpHedgeTriggerMoney  = 100.0;           // Basket floating loss that triggers/tops-up hedge
input double   InpHedgeCloseLossMoney= 5.0;             // Close hedge when basket loss recovers to within this (0 = close only on basket close)
input double   InpHedgeLotMultiplier = 1.00;            // Hedge lots = grid lots x this multiplier
input double   InpMaxHedgeLots       = 10.0;            // Max hedge lots per direction
input bool     InpTopUpHedge         = true;            // Top hedge up to multiplier x grid lots as grid grows
input bool     InpCloseHedgeOnBasket = true;            // Close hedge(s) when the grid basket closes
input double   InpHedgeTakeProfitMoney = 0.0;           // Close hedge at this profit (0 = off)

//--- Equity safety ---------------------------------------------------
input group "=== Equity safety ==="
input bool     InpUseEquityStopOut   = true;            // Close EVERYTHING and halt at equity floor
input double   InpEquityStopOutPct   = 25.0;            // ... when equity <= balance x (1 - pct/100)
input double   InpEquityStopOutMoney = 0.0;             // ... or when equity <= balance - this amount (0 = off)

//--- Filters ---------------------------------------------------------
input group "=== Filters ==="
input int      InpMaxSpreadPoints    = 30;              // Max spread to open new positions (points, 0 = off)
input bool     InpUseTimeFilter      = false;           // Only open new positions in a time window
input int      InpTimeStartHour      = 8;               // ... window start hour (server time)
input int      InpTimeEndHour        = 21;              // ... window end hour (server time)
input bool     InpUseTrendFilter     = false;           // Only trade grids aligned with the trend (gold!)
input ENUM_TIMEFRAMES InpTrendTimeframe = PERIOD_H1;    // ... trend timeframe
input int      InpTrendFastPeriod    = 20;              // ... fast EMA period
input int      InpTrendSlowPeriod    = 50;              // ... slow EMA period

//--- Visuals ---------------------------------------------------------
input group "=== Visuals ==="
input bool     InpDrawLevels         = true;            // Draw average-price line on chart
input bool     InpShowPanel          = true;            // Show status panel (Comment)

//+------------------------------------------------------------------+
//| Globals                                                           |
//+------------------------------------------------------------------+
CTrade         trade;
bool           g_isHedgingAccount = true;
datetime       g_lastDraw         = 0;
datetime       g_lastBlockLog     = 0;
int            g_maFast           = INVALID_HANDLE;
int            g_maSlow           = INVALID_HANDLE;
int            g_atr              = INVALID_HANDLE;


struct BasketStats
{
   int      count;        // number of positions
   double   totalLots;    // sum of lots
   double   avgPrice;     // volume-weighted average open price
   double   extremePrice; // BUY: lowest open price | SELL: highest open price
   double   profitMoney;  // profit + swap + commission
   double   profitPoints; // favorable move of avg price in points
};

//+------------------------------------------------------------------+
//| Helpers                                                           |
//+------------------------------------------------------------------+
double  PointSize()  { return SymbolInfoDouble(_Symbol, SYMBOL_POINT); }

string GridComment(bool isHedge, ENUM_POSITION_TYPE type)
{
   return StringFormat("%s|%s|%s", InpCommentPrefix,
                       isHedge ? "HEDGE" : "GRID",
                       type == POSITION_TYPE_BUY ? "BUY" : "SELL");
}

long MagicFor(bool isHedge) { return isHedge ? InpMagic + 1 : InpMagic; }

string GVSymbolLimit()
{
   // strip path-unfriendly chars just in case
   string s = _Symbol;
   StringReplace(s, "/", "-");
   StringReplace(s, ".", "-");
   return s;
}

string GVName(string tag)
{
   // Global variables are per-terminal, keep them short & unique
   return StringFormat("QEA_%I64d_%s_%s", InpMagic, GVSymbolLimit(), tag);
}
string PeakGV(ENUM_POSITION_TYPE type) { return GVName(type == POSITION_TYPE_BUY ? "PK_BUY" : "PK_SELL"); }
string HaltGV() { return GVName("HALT"); }

double NormalizeLots(double lots)
{
   double minLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxLot  = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double step    = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   if(step <= 0.0) step = 0.01;
   lots = MathFloor(lots / step) * step;
   lots = MathMax(lots, minLot);
   lots = MathMin(lots, MathMin(maxLot, InpMaxLot));
   int digits = (int)MathMax(0, (int)MathCeil(-MathLog10(step)));
   return NormalizeDouble(lots, digits);
}

double MinVolumeStep()
{
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   return (step > 0.0) ? step : 0.01;
}

double BasketLotsForLevel(int level)
{
   double lots = InpBaseLot;
   switch(InpLotMode)
   {
      case LOT_MULTIPLIER: lots = InpBaseLot * MathPow(InpLotMultiplier, level); break;
      case LOT_ADDITIVE:   lots = InpBaseLot + InpLotAdditiveStep * level;       break;
      default:             lots = InpBaseLot;                                    break;
   }
   return NormalizeLots(lots);
}

//+------------------------------------------------------------------+
//| Stats over open positions (grid = magic, hedge = magic+1)         |
//+------------------------------------------------------------------+
BasketStats CollectStats(ENUM_POSITION_TYPE type, bool isHedge)
{
   BasketStats st;
   st.count = 0; st.totalLots = 0.0; st.avgPrice = 0.0;
   st.extremePrice = 0.0; st.profitMoney = 0.0; st.profitPoints = 0.0;

   long magic = MagicFor(isHedge);
   double priceSum = 0.0;
   double extreme  = (type == POSITION_TYPE_BUY) ? DBL_MAX : -DBL_MAX;

   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((long)PositionGetInteger(POSITION_MAGIC) != magic) continue;
      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) != type) continue;

      double lots   = PositionGetDouble(POSITION_VOLUME);
      double price  = PositionGetDouble(POSITION_PRICE_OPEN);
      double profit = PositionGetDouble(POSITION_PROFIT)
                    + PositionGetDouble(POSITION_SWAP)
                    + PositionGetDouble(POSITION_COMMISSION);

      st.count++;
      st.totalLots   += lots;
      st.profitMoney += profit;
      priceSum       += lots * price;
      if(type == POSITION_TYPE_BUY) extreme = MathMin(extreme, price);
      else                          extreme = MathMax(extreme, price);
   }

   if(st.count > 0)
   {
      st.avgPrice     = priceSum / st.totalLots;
      st.extremePrice = extreme;
      double px = (type == POSITION_TYPE_BUY)
                  ? SymbolInfoDouble(_Symbol, SYMBOL_BID)
                  : SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      st.profitPoints = (type == POSITION_TYPE_BUY)
                        ? (px - st.avgPrice) / PointSize()
                        : (st.avgPrice - px) / PointSize();
   }
   return st;
}

double CurrentSpreadPoints()
{
   return (SymbolInfoDouble(_Symbol, SYMBOL_ASK)
         -  SymbolInfoDouble(_Symbol, SYMBOL_BID)) / PointSize();
}

// Pick the filling mode the SYMBOL actually supports.
// Strategy Tester symbols sometimes report SYMBOL_FILLING_MODE = 0; RETURN is the
// safest fallback there. Prevents the classic 10030 "invalid filling mode" that
// makes an EA silently place zero orders in the tester.
ENUM_ORDER_TYPE_FILLING SelectFilling()
{
   long mode = SymbolInfoInteger(_Symbol, SYMBOL_FILLING_MODE);
   if((mode & SYMBOL_FILLING_FOK) != 0) return ORDER_FILLING_FOK;
   if((mode & SYMBOL_FILLING_IOC) != 0) return ORDER_FILLING_IOC;
   return ORDER_FILLING_RETURN;
}

string FillingName()
{
   ENUM_ORDER_TYPE_FILLING f = SelectFilling();
   if(f == ORDER_FILLING_FOK)    return "FOK";
   if(f == ORDER_FILLING_IOC)    return "IOC";
   return "RETURN";
}

// +1 = uptrend (fast EMA > slow EMA), -1 = downtrend, 0 = unknown/neutral
int TrendBias()
{
   if(!InpUseTrendFilter)                                   return 0;
   if(g_maFast == INVALID_HANDLE || g_maSlow == INVALID_HANDLE) return 0;

   double f[], s[];
   ArraySetAsSeries(f, true);
   ArraySetAsSeries(s, true);
   if(CopyBuffer(g_maFast, 0, 0, 1, f) < 1) return 0;
   if(CopyBuffer(g_maSlow, 0, 0, 1, s) < 1) return 0;

   if(f[0] > s[0]) return  1;
   if(f[0] < s[0]) return -1;
   return 0;
}

// Grid spacing in price terms. With ATR scaling enabled the floor is the
// fixed step; real spacing expands with volatility (gold: ATR swings are big).
double EffectiveStepPrice()
{
   double stepPx = InpGridStepPoints * PointSize();
   if(InpUseATRStep && g_atr != INVALID_HANDLE)
   {
      double a[];
      ArraySetAsSeries(a, true);
      if(CopyBuffer(g_atr, 0, 0, 1, a) >= 1 && a[0] > 0.0)
         stepPx = MathMax(stepPx, a[0] * InpATRStepMultiplier);
   }
   return stepPx;
}

// Throttled logging of WHY an entry was blocked (max one line per 30s)
void LogBlocked(string reason)
{
   if(!InpDiagnostics) return;
   datetime now = TimeCurrent();
   if(now - g_lastBlockLog < 30) return;
   g_lastBlockLog = now;
   PrintFormat("QEA: entries blocked - %s", reason);
}

//+------------------------------------------------------------------+
//| Order helpers                                                     |
//+------------------------------------------------------------------+
// Send a market order; if the broker/tester rejects the filling mode, walk
// the remaining filling modes instead of failing mute.
bool SendMarket(ENUM_POSITION_TYPE type, double lots, string comment)
{
   ENUM_ORDER_TYPE_FILLING fills[3] = { ORDER_FILLING_FOK, ORDER_FILLING_IOC, ORDER_FILLING_RETURN };

   ENUM_ORDER_TYPE_FILLING order[3];
   int idx = 0;
   ENUM_ORDER_TYPE_FILLING pref = SelectFilling();
   order[idx++] = pref;
   for(int i = 0; i < 3; i++)
      if(fills[i] != pref) order[idx++] = fills[i];

   for(int i = 0; i < 3; i++)
   {
      trade.SetTypeFilling(order[i]);
      bool ok = (type == POSITION_TYPE_BUY)
                ? trade.Buy(lots, _Symbol, 0.0, 0.0, 0.0, comment)
                : trade.Sell(lots, _Symbol, 0.0, 0.0, 0.0, comment);
      if(ok)
      {
         if(i > 0 && InpVerboseLog)
            PrintFormat("QEA: order filled after filling-mode fallback (attempt %d)", i + 1);
         return true;
      }
      // 10030 (TRADE_RETCODE_INVALID_FILL) -> try the next filling mode.
      // Any other error: stop, retrying the same order can only double-fill risk.
      if(trade.ResultRetcode() != TRADE_RETCODE_INVALID_FILL)
         return false;
   }
   return false;
}


bool OpenPosition(ENUM_POSITION_TYPE type, double lots, bool isHedge, string reason)
{
   lots = NormalizeLots(lots);
   if(lots <= 0.0) return false;

   double totalGridLots = CollectStats(POSITION_TYPE_BUY,  false).totalLots
                        + CollectStats(POSITION_TYPE_SELL, false).totalLots;
   if(!isHedge && totalGridLots + lots > InpMaxTotalLots)
   {
      Print("QEA: blocked by MaxTotalLots cap (", InpMaxTotalLots, ")");
      return false;
   }

   trade.SetExpertMagicNumber(MagicFor(isHedge));
   trade.SetDeviationInPoints(InpSlippagePoints);

   string comment = GridComment(isHedge, type);
   bool ok = SendMarket(type, lots, comment);
   if(!ok)
      PrintFormat("QEA: %s %s %.2f FAILED: retcode=%d %s",
                  isHedge ? "HEDGE" : "GRID",
                  type == POSITION_TYPE_BUY ? "BUY" : "SELL",
                  lots, trade.ResultRetcode(), trade.ResultRetcodeDescription());
   else if(InpVerboseLog)
      PrintFormat("QEA: opened %s %s %.2f lots (%s)",
                  isHedge ? "HEDGE" : "GRID",
                  type == POSITION_TYPE_BUY ? "BUY" : "SELL", lots, reason);
   return ok;
}

bool ClosePositionsOf(ENUM_POSITION_TYPE type, bool isHedge, string reason)
{
   long magic = MagicFor(isHedge);
   bool allOk = true;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != _Symbol) continue;
      if((long)PositionGetInteger(POSITION_MAGIC) != magic) continue;
      if((ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE) != type) continue;
      if(!trade.PositionClose(ticket))
      {
         allOk = false;
         PrintFormat("QEA: failed to close #%I64u: retcode=%d %s",
                     ticket, trade.ResultRetcode(), trade.ResultRetcodeDescription());
      }
   }
   if(allOk && InpVerboseLog)
      PrintFormat("QEA: closed %s %s basket (%s)",
                  isHedge ? "HEDGE" : "GRID",
                  type == POSITION_TYPE_BUY ? "BUY" : "SELL", reason);
   return allOk;
}

void CloseEverything(string reason)
{
   ENUM_POSITION_TYPE types[2] = { POSITION_TYPE_BUY, POSITION_TYPE_SELL };
   for(int i = 0; i < 2; i++)
   {
      ClosePositionsOf(types[i], false, reason);
      ClosePositionsOf(types[i], true,  reason);
   }
   GlobalVariableSet(PeakGV(POSITION_TYPE_BUY),  0.0);
   GlobalVariableSet(PeakGV(POSITION_TYPE_SELL), 0.0);
}

//+------------------------------------------------------------------+
//| Filters                                                           |
//+------------------------------------------------------------------+
bool SpreadOK()
{
   if(InpMaxSpreadPoints <= 0) return true;
   return CurrentSpreadPoints() <= InpMaxSpreadPoints;
}

bool TimeOK()
{
   if(!InpUseTimeFilter) return true;
   MqlDateTime t;
   TimeToStruct(TimeTradeServer(), t);
   int h = t.hour;
   if(InpTimeStartHour == InpTimeEndHour) return true;
   if(InpTimeStartHour < InpTimeEndHour)
      return (h >= InpTimeStartHour && h < InpTimeEndHour);
   // overnight window e.g. 21 -> 7
   return (h >= InpTimeStartHour || h < InpTimeEndHour);
}

bool HaltActive()
{
   if(!GlobalVariableCheck(HaltGV())) return false;
   return GlobalVariableGet(HaltGV()) >= 1.0;
}

void SetHalt(bool on)
{
   if(on) GlobalVariableSet(HaltGV(), 1.0);
   else   GlobalVariableDel(HaltGV());
}

//+------------------------------------------------------------------+
//| Equity stop-out: close everything and halt                        |
//+------------------------------------------------------------------+
bool EquityStopOutTriggered()
{
   if(!InpUseEquityStopOut) return false;
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);

   double pctFloor   = balance * (1.0 - InpEquityStopOutPct / 100.0);
   bool   pctBreach  = InpEquityStopOutPct > 0.0 && equity <= pctFloor;
   bool   moneyBreach= InpEquityStopOutMoney > 0.0
                       && equity <= balance - InpEquityStopOutMoney;

   if(pctBreach || moneyBreach)
   {
      PrintFormat("QEA: EQUITY STOP-OUT triggered (equity=%.2f balance=%.2f). Closing everything and halting.",
                  equity, balance);
      CloseEverything("equity stop-out");
      SetHalt(true);
      return true;
   }
   return false;
}

//+------------------------------------------------------------------+
//| Peak (trailing) profit tracking, persisted across restarts        |
//+------------------------------------------------------------------+
double GetPeak(ENUM_POSITION_TYPE type)
{
   string gv = PeakGV(type);
   if(!GlobalVariableCheck(gv)) return 0.0;
   return GlobalVariableGet(gv);
}
void   SetPeak(ENUM_POSITION_TYPE type, double v) { GlobalVariableSet(PeakGV(type), v); }
void   ResetPeak(ENUM_POSITION_TYPE type)         { GlobalVariableSet(PeakGV(type), 0.0); }

//+------------------------------------------------------------------+
//| Basket management                                                 |
//+------------------------------------------------------------------+
void ManageBasket(ENUM_POSITION_TYPE type)
{
   BasketStats st = CollectStats(type, /*isHedge=*/false);
   if(st.count == 0)
   {
      if(InpResetPeakOnBasket) ResetPeak(type);
      // If grid basket is flat but hedge remains, close it too
      if(InpCloseHedgeOnBasket)
      {
         ENUM_POSITION_TYPE opp = (type == POSITION_TYPE_BUY) ? POSITION_TYPE_SELL : POSITION_TYPE_BUY;
         BasketStats hedgeSt = CollectStats(opp, /*isHedge=*/true);
         if(hedgeSt.count > 0) ClosePositionsOf(opp, true, "basket closed");
      }
      return;
   }

   double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   double px  = (type == POSITION_TYPE_BUY) ? bid : ask;

   //-- 1) Basket take-profit (money) --------------------------------
   bool tpHit = false;
   if(InpBasketTPMoney > 0.0 && st.profitMoney >= InpBasketTPMoney) tpHit = true;
   if(!tpHit && InpBasketTPPoints > 0 && st.profitPoints >= InpBasketTPPoints) tpHit = true;

   //-- 2) Auto-trailing once in profit ------------------------------
   double peak = GetPeak(type);
   if(st.profitMoney > peak) { peak = st.profitMoney; SetPeak(type, peak); }

   bool trailHit = false;
   if(InpUseTrailing && peak >= InpTrailStartMoney)
   {
      double floorLevel = peak - InpTrailGivebackMoney;
      if(st.profitMoney <= floorLevel)
      {
         trailHit = true;
         PrintFormat("QEA: TRAIL triggered %s (peak=%.2f now=%.2f giveback=%.2f)",
                     type == POSITION_TYPE_BUY ? "BUY" : "SELL",
                     peak, st.profitMoney, InpTrailGivebackMoney);
      }
   }

   if(tpHit || trailHit)
   {
      string why = tpHit ? "basket TP" : "trailing stop";
      ClosePositionsOf(type, false, why);
      if(InpCloseHedgeOnBasket)
      {
         ENUM_POSITION_TYPE opp = (type == POSITION_TYPE_BUY) ? POSITION_TYPE_SELL : POSITION_TYPE_BUY;
         ClosePositionsOf(opp, true, "basket closed");
      }
      ResetPeak(type);
      return;
   }

   //-- 3) Grid adds ---------------------------------------------------
   if(!DirectionAllowed(type)) return;         // no counter-trend ladder adds
   if(st.count >= InpMaxGridLevels) return;   // pyramid limit reached
   if(!SpreadOK() || !TimeOK() || HaltActive()) return;

   double stepPx = EffectiveStepPrice();
   bool   add    = false;
   if(type == POSITION_TYPE_BUY  && px <= st.extremePrice - stepPx) add = true;
   if(type == POSITION_TYPE_SELL && px >= st.extremePrice + stepPx) add = true;
   if(!add) return;

   double lots = BasketLotsForLevel(st.count);   // next level index = current count
   OpenPosition(type, lots, /*isHedge=*/false, StringFormat("grid level %d", st.count + 1));
}

void ManageHedging(ENUM_POSITION_TYPE gridType)
{
   if(!InpUseHedging) return;
   // Hedge sits in the OPPOSITE direction of the grid basket
   ENUM_POSITION_TYPE hedgeType = (gridType == POSITION_TYPE_BUY) ? POSITION_TYPE_SELL : POSITION_TYPE_BUY;

   BasketStats grid  = CollectStats(gridType, /*isHedge=*/false);
   BasketStats hedge = CollectStats(hedgeType, /*isHedge=*/true);

   if(grid.count == 0)
   {
      if(InpCloseHedgeOnBasket && hedge.count > 0)
         ClosePositionsOf(hedgeType, true, "grid basket flat");
      return;
   }

   // basket loss = negative floating P/L
   double loss = -grid.profitMoney;

   //-- close hedge conditions -----------------------------------------
   bool closeHedge = false;
   if(InpHedgeCloseLossMoney > 0.0 && loss <= InpHedgeCloseLossMoney)
      closeHedge = true;                    // basket recovered to within X of breakeven
   if(InpHedgeTakeProfitMoney > 0.0 && hedge.profitMoney >= InpHedgeTakeProfitMoney)
      closeHedge = true;                    // hedge itself hit profit target

   if(closeHedge && hedge.count > 0)
   {
      ClosePositionsOf(hedgeType, true, "hedge close condition");
      return;
   }

   //-- open / top-up hedge -------------------------------------------
   if(loss < InpHedgeTriggerMoney) return;  // not deep enough yet
   if(!SpreadOK() || HaltActive()) return;

   double targetHedgeLots = NormalizeLots(grid.totalLots * InpHedgeLotMultiplier);
   targetHedgeLots = MathMin(targetHedgeLots, InpMaxHedgeLots);

   if(hedge.count == 0)
   {
      OpenPosition(hedgeType, targetHedgeLots, true, "hedge trigger");
      return;
   }

   if(InpTopUpHedge && hedge.totalLots + MinVolumeStep() <= targetHedgeLots)
   {
      double addLots = NormalizeLots(targetHedgeLots - hedge.totalLots);
      OpenPosition(hedgeType, addLots, true, "hedge top-up");
   }
}

//+------------------------------------------------------------------+
//| Direction gate                                                    |
//+------------------------------------------------------------------+
bool DirectionAllowed(ENUM_POSITION_TYPE type)
{
   bool gridAllows = true;
   if(InpGridMode == GRID_BUY_ONLY)  gridAllows = (type == POSITION_TYPE_BUY);
   if(InpGridMode == GRID_SELL_ONLY) gridAllows = (type == POSITION_TYPE_SELL);
   if(!gridAllows) return false;

   // Trend filter: only trade in the direction of the higher-timeframe trend.
   // Neutral/unknown bias leaves both directions allowed (grids like chop).
   if(InpUseTrendFilter)
   {
      int bias = TrendBias();
      if(bias > 0 && type != POSITION_TYPE_BUY)  return false;
      if(bias < 0 && type != POSITION_TYPE_SELL) return false;
   }
   return true;
}

//+------------------------------------------------------------------+
//| Anchor entries                                                    |
//+------------------------------------------------------------------+
void TryAnchor(ENUM_POSITION_TYPE type)
{
   if(!DirectionAllowed(type)) return;
   if(HaltActive())
   {
      LogBlocked("equity stop-out halt is latched (clear with InpResetHaltOnInit=true)");
      return;
   }
   if(!SpreadOK())
   {
      LogBlocked(StringFormat("spread %.1f pts > InpMaxSpreadPoints=%d (set 0 to disable)",
                              CurrentSpreadPoints(), InpMaxSpreadPoints));
      return;
   }
   if(!TimeOK())
   {
      LogBlocked(StringFormat("outside time filter %02d:00-%02d:00 server time",
                              InpTimeStartHour, InpTimeEndHour));
      return;
   }

   BasketStats st = CollectStats(type, false);
   if(st.count > 0) return;                    // basket already running

   double lots = BasketLotsForLevel(0);
   for(int i = 0; i < InpInitialOrders; i++)
      OpenPosition(type, lots, false, "anchor");
}

//+------------------------------------------------------------------+
//| Chart cosmetics                                                   |
//+------------------------------------------------------------------+
void DrawLevels()
{
   if(!InpDrawLevels) return;
   if(TimeCurrent() - g_lastDraw < 2) return;   // throttle
   g_lastDraw = TimeCurrent();

   string prefix = StringFormat("QEA_%I64d_", InpMagic);
   ObjectDelete(0, prefix + "avg_buy");
   ObjectDelete(0, prefix + "avg_sell");

   BasketStats buy  = CollectStats(POSITION_TYPE_BUY,  false);
   BasketStats sell = CollectStats(POSITION_TYPE_SELL, false);
   if(buy.count  > 0) DrawHLine(prefix + "avg_buy",  buy.avgPrice,  clrDeepSkyBlue, STYLE_DASH);
   if(sell.count > 0) DrawHLine(prefix + "avg_sell", sell.avgPrice, clrOrangeRed,   STYLE_DASH);
}

void DrawHLine(string name, double price, color clr, ENUM_LINE_STYLE style)
{
   if(ObjectFind(0, name) < 0)
      ObjectCreate(0, name, OBJ_HLINE, 0, 0, price);
   ObjectSetDouble(0, name, OBJPROP_PRICE, price);
   ObjectSetInteger(0, name, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, name, OBJPROP_STYLE, style);
   ObjectSetInteger(0, name, OBJPROP_WIDTH, 1);
   ObjectSetInteger(0, name, OBJPROP_BACK, true);
}

void ShowPanel()
{
   if(!InpShowPanel) return;
   BasketStats buy  = CollectStats(POSITION_TYPE_BUY,  false);
   BasketStats sell = CollectStats(POSITION_TYPE_SELL, false);
   BasketStats hb   = CollectStats(POSITION_TYPE_BUY,  true);
   BasketStats hs   = CollectStats(POSITION_TYPE_SELL, true);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   string halt    = HaltActive() ? " *** HALTED (equity stop-out) ***" : "";

   Comment(StringFormat(
      "MAHustler QuantEA v2.0 | %s%s\n"
      "BUY  grid: n=%d lots=%.2f avg=%.5f P/L=%.2f peak=%.2f\n"
      "SELL grid: n=%d lots=%.2f avg=%.5f P/L=%.2f peak=%.2f\n"
      "Hedges  : BUY=%d (%.2f lots)  SELL=%d (%.2f lots)\n"
      "Account : equity=%.2f balance=%.2f margin-mode=%s",
      _Symbol, halt,
      buy.count,  buy.totalLots,  buy.avgPrice,  buy.profitMoney,  GetPeak(POSITION_TYPE_BUY),
      sell.count, sell.totalLots, sell.avgPrice, sell.profitMoney, GetPeak(POSITION_TYPE_SELL),
      hb.count, hb.totalLots, hs.count, hs.totalLots,
      equity, balance, AccountMarginModeDescription()));
}

string AccountMarginModeDescription()
{
   long mode = AccountInfoInteger(ACCOUNT_MARGIN_MODE);
   if(mode == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING) return "hedging";
   if(mode == ACCOUNT_MARGIN_MODE_EXCHANGE)       return "exchange";
   return "netting";
}

//+------------------------------------------------------------------+
//| Lifecycle                                                         |
//+------------------------------------------------------------------+
int OnInit()
{
   // GV names are built per symbol+magic via GVSymbolLimit()/GVName() - keep terminal GVs short.

   long mode = AccountInfoInteger(ACCOUNT_MARGIN_MODE);
   g_isHedgingAccount = (mode == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING);

   if(!g_isHedgingAccount)
   {
      if(InpGridMode == GRID_BOTH)
         Print("QEA: WARNING - BOTH direction mode needs a HEDGING account. Netting will net buys against sells. Switch broker account mode or set Grid direction to BuyOnly/SellOnly.");
      if(InpUseHedging)
         Print("QEA: WARNING - hedging is disabled on netting accounts (hedges would net against the grid).");
   }

   if(InpResetHaltOnInit) SetHalt(false);
   if(HaltActive())       Print("QEA: HALT is active from a previous equity stop-out. Set InpResetHaltOnInit=true to clear it.");

   if(InpUseTrendFilter)
   {
      g_maFast = iMA(_Symbol, InpTrendTimeframe, InpTrendFastPeriod, 0, MODE_EMA, PRICE_CLOSE);
      g_maSlow = iMA(_Symbol, InpTrendTimeframe, InpTrendSlowPeriod, 0, MODE_EMA, PRICE_CLOSE);
      if(g_maFast == INVALID_HANDLE || g_maSlow == INVALID_HANDLE)
         Print("QEA: WARNING - trend filter handles failed to create; filter inactive (all directions allowed).");
      else
         PrintFormat("QEA: trend filter ON %s EMA(%d/%d)", EnumToString(InpTrendTimeframe), InpTrendFastPeriod, InpTrendSlowPeriod);
   }
   if(InpUseATRStep)
   {
      g_atr = iATR(_Symbol, InpATRTimeframe, InpATRPeriod);
      if(g_atr == INVALID_HANDLE)
         Print("QEA: WARNING - ATR handle failed to create; using fixed step points.");
      else
         PrintFormat("QEA: ATR step ON %s ATR(%d) x %.2f (floor %d pts)", EnumToString(InpATRTimeframe), InpATRPeriod, InpATRStepMultiplier, InpGridStepPoints);
   }

   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePoints);
   trade.SetTypeFilling(SelectFilling());

   // Diagnostics: the fastest way to debug "EA places no trades" in the tester
   if(InpDiagnostics)
   {
      PrintFormat("QEA diag: symbol=%s digits=%d point=%.5f vol_min=%.2f vol_step=%.2f "
                  "spread_now=%.1f pts filling=%s margin_mode=%s deposit(bal)=%.2f equity=%.2f",
                  _Symbol,
                  (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS),
                  PointSize(),
                  SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN),
                  SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP),
                  CurrentSpreadPoints(),
                  FillingName(),
                  AccountMarginModeDescription(),
                  AccountInfoDouble(ACCOUNT_BALANCE),
                  AccountInfoDouble(ACCOUNT_EQUITY));
      if(CurrentSpreadPoints() > InpMaxSpreadPoints && InpMaxSpreadPoints > 0)
         PrintFormat("QEA diag: WARNING current spread (%.1f) exceeds InpMaxSpreadPoints (%d) - the EA will not open positions until it narrows. Set it to 0 to disable the filter.",
                     CurrentSpreadPoints(), InpMaxSpreadPoints);
   }

   PrintFormat("QEA v2.0 initialized on %s | mode=%s | step=%d pts | maxLevels=%d | baseLot=%.2f | x%.2f",
               _Symbol, AccountMarginModeDescription(), InpGridStepPoints, InpMaxGridLevels,
               InpBaseLot, InpLotMultiplier);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   if(g_maFast != INVALID_HANDLE) IndicatorRelease(g_maFast);
   if(g_maSlow != INVALID_HANDLE) IndicatorRelease(g_maSlow);
   if(g_atr    != INVALID_HANDLE) IndicatorRelease(g_atr);

   Comment("");
   string prefix = StringFormat("QEA_%I64d_", InpMagic);
   ObjectDelete(0, prefix + "avg_buy");
   ObjectDelete(0, prefix + "avg_sell");
}

void OnTick()
{
   //-- 0) hard safety check first
   if(EquityStopOutTriggered()) { ShowPanel(); return; }

   //-- 1) manage open grid baskets (TP / trailing / grid adds)
   if(DirectionAllowed(POSITION_TYPE_BUY))  ManageBasket(POSITION_TYPE_BUY);
   if(DirectionAllowed(POSITION_TYPE_SELL)) ManageBasket(POSITION_TYPE_SELL);

   //-- 2) manage hedges (needs hedging account to make sense)
   if(g_isHedgingAccount)
   {
      if(DirectionAllowed(POSITION_TYPE_BUY))  ManageHedging(POSITION_TYPE_BUY);
      if(DirectionAllowed(POSITION_TYPE_SELL)) ManageHedging(POSITION_TYPE_SELL);
   }

   //-- 3) open anchors if flat
   TryAnchor(POSITION_TYPE_BUY);
   TryAnchor(POSITION_TYPE_SELL);

   //-- 4) cosmetics
   DrawLevels();
   ShowPanel();
}
//+------------------------------------------------------------------+
