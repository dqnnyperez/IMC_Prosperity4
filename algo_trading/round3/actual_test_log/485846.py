"""
IMC Prosperity 4 Round 3 hybrid researched strategy.

Goal of this version:
- Stop overtrading the OTM vouchers that were acting like informed sell-flow traps.
- Keep full-size passive quotes where the historical microstructure actually paid:
  HYDROGEL_PACK, VEV_4000, and VEV_4500.
- Add Frankfurt-style active IV scalping on the only useful middle strikes:
  VEV_5000, VEV_5100, VEV_5200.
- Keep _log_quotes() inside Trader and call it from run().
"""

from datamodel import OrderDepth, TradingState, Order
from typing import Any, Dict, List, Optional, Tuple
import math
import json


# =============================================================================
# Black Scholes
# =============================================================================

SQRT_HALF = 0.7071067811865476

def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x * SQRT_HALF))

def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / 2.5066282746310002

def bs_call(S: float, K: float, T: float, sigma: float) -> float:
    if S <= 0.0 or K <= 0.0:
        return 0.0
    if T <= 1e-9 or sigma <= 1e-9:
        return max(0.0, S - K)
    sq = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / sq
    d2 = d1 - sq
    return S * norm_cdf(d1) - K * norm_cdf(d2)

def bs_delta(S: float, K: float, T: float, sigma: float) -> float:
    if S <= 0.0 or K <= 0.0:
        return 0.0
    if T <= 1e-9 or sigma <= 1e-9:
        return 1.0 if S > K else 0.0
    sq = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + 0.5 * sigma * sigma * T) / sq
    return norm_cdf(d1)

def implied_vol_call(price: float, S: float, K: float, T: float) -> Optional[float]:
    if S <= 0.0 or K <= 0.0 or T <= 0.0:
        return None
    intrinsic = max(0.0, S - K)
    if price <= intrinsic + 0.05 or price >= S:
        return None
    lo = 0.001
    hi = 2.0
    if bs_call(S, K, T, hi) < price:
        return None
    for _ in range(36):
        mid = 0.5 * (lo + hi)
        if bs_call(S, K, T, mid) < price:
            lo = mid
        else:
            hi = mid
    ans = 0.5 * (lo + hi)
    if ans < 0.01 or ans > 1.50:
        return None
    return ans


# =============================================================================
# Book helpers
# =============================================================================

def best_bid(od: OrderDepth) -> Optional[int]:
    return max(od.buy_orders.keys()) if od.buy_orders else None

def best_ask(od: OrderDepth) -> Optional[int]:
    return min(od.sell_orders.keys()) if od.sell_orders else None

def worst_bid(od: OrderDepth) -> Optional[int]:
    return min(od.buy_orders.keys()) if od.buy_orders else None

def worst_ask(od: OrderDepth) -> Optional[int]:
    return max(od.sell_orders.keys()) if od.sell_orders else None

def book_mid(od: OrderDepth) -> Optional[float]:
    bb = best_bid(od)
    ba = best_ask(od)
    if bb is not None and ba is not None:
        return 0.5 * (bb + ba)
    if bb is not None:
        return float(bb)
    if ba is not None:
        return float(ba)
    return None

def spread(od: OrderDepth) -> Optional[int]:
    bb = best_bid(od)
    ba = best_ask(od)
    if bb is None or ba is None:
        return None
    return int(ba - bb)

def level_count(od: OrderDepth) -> Tuple[int, int]:
    return len(od.buy_orders), len(od.sell_orders)

def l3_signal(od: OrderDepth) -> int:
    """
    +1 means one-sided ask depth and historical next move tends to go up.
    -1 means one-sided bid depth and historical next move tends to go down.
    """
    b, a = level_count(od)
    if b >= 3 and a < 3:
        return -1
    if a >= 3 and b < 3:
        return 1
    return 0


# =============================================================================
# Constants fitted to current Round 3 dataset
# =============================================================================

HP = "HYDROGEL_PACK"
UNDERLYING = "VELVETFRUIT_EXTRACT"

STRIKES: Dict[str, float] = {
    "VEV_4000": 4000.0,
    "VEV_4500": 4500.0,
    "VEV_5000": 5000.0,
    "VEV_5100": 5100.0,
    "VEV_5200": 5200.0,
    "VEV_5300": 5300.0,
    "VEV_5400": 5400.0,
    "VEV_5500": 5500.0,
    "VEV_6000": 6000.0,
    "VEV_6500": 6500.0,
}
VOUCHERS: List[str] = list(STRIKES.keys())

POS_LIMIT: Dict[str, int] = {
    HP: 200,
    UNDERLYING: 200,
    **{sym: 300 for sym in VOUCHERS},
}

# Middle strikes where taking visible mispricing was positive in the current data.
ACTIVE_IV = ["VEV_5000", "VEV_5100", "VEV_5200"]
# OTM strikes where the market consistently prices ABOVE Black-Scholes — short
# premium pays as long as we cap exposure (no two-sided MM, sell-only).
SHORT_PREMIUM = ["VEV_5300", "VEV_5400", "VEV_5500"]

# Passive spread capture products. 4500 rarely fills, but full-size quote is cheap.
PASSIVE_MM = ["VEV_4000", "VEV_4500"]

# Do not bid these. Historical flow is almost all sell-flow into the bid.
SKIP_BID_OPTIONS = {"VEV_5300", "VEV_5400", "VEV_5500", "VEV_6000", "VEV_6500"}

# TTE at Round 3 live start is 5 days.
BASE_TTE_DAYS = 5.0
TICKS_PER_DAY = 1_000_000.0
DAYS_PER_YEAR = 365.0
MIN_TTE_YEARS = 0.25 / DAYS_PER_YEAR

# Smile coefficients refit on current CSV. Core is used near the money.
GLOBAL_A = 0.14851457
GLOBAL_B = -0.00227349
GLOBAL_C = 0.22683284
CORE_A = 0.02791249
CORE_B = 0.00240147
CORE_C = 0.23074744

# Frankfurt style normalized theoretical difference.
DIFF_ALPHA = 2.0 / (20.0 + 1.0)
ABS_ALPHA = 2.0 / (100.0 + 1.0)
IV_TAKE_EDGE = {
    "VEV_5000": 0.18,
    "VEV_5100": 0.18,
    "VEV_5200": 0.18,
}
# If absolute normalized diff is too small, do not force trades.
MIN_SWITCH = {
    "VEV_5000": 0.05,
    "VEV_5100": 0.05,
    "VEV_5200": 0.05,
}

# Short-premium edge thresholds (ticks above BS theoretical) and per-strike
# position caps. Edge is large for VEV_5300+ because the market structurally
# prices these above BS.
SHORT_PREM_EDGE = {
    "VEV_5300": 15.0,
    "VEV_5400": 15.0,
    "VEV_5500": 15.0,
}
SHORT_PREM_CAP = {
    "VEV_5300": 280,
    "VEV_5400": 280,
    "VEV_5500": 280,
}

# HYDROGEL_PACK mean-reversion controls copied from `458271.py`.
HP_EMA_WINDOW = 640
HP_Z_THRESHOLD = 1.76
HP_STD_FLOOR = 1.0

# VEV/VFE mean-reversion controls kept from the current strategy. VEV_4000 is
# deep ITM with delta ≈1, so the same mean-reversion edge can be expressed
# through it with a much wider L1 spread (~21 ticks) and a higher position
# limit (300).
MR_HALFLIFE = {
    UNDERLYING: 200.0,
    "VEV_4000": 500.0,
}
MR_WARMUP = {
    UNDERLYING: 48,
    "VEV_4000": 48,
}
MR_TAKE_Z = {
    UNDERLYING: 1.60,
    "VEV_4000": 1.30,
}
MR_MAKE_Z = {
    UNDERLYING: 1.40,
    "VEV_4000": 0.10,
}
MR_STD_FLOOR = {
    UNDERLYING: 1.0,
    "VEV_4000": 1.0,
}
MR_MAX_TAKE = {
    UNDERLYING: 35,
    "VEV_4000": 25,
}
MR_MAX_MAKE = {
    UNDERLYING: 70,
    "VEV_4000": 80,
}
MR_MIN_SPREAD = {
    UNDERLYING: 2,
    "VEV_4000": 4,
}
MR_INV_SKEW = {
    UNDERLYING: 0.10,
    "VEV_4000": 0.10,
}

DEEP_ITM_MIN_SPREAD = {
    "VEV_4000": 10,
    "VEV_4500": 8,
}

# Underlying is not a main PnL source here. Only quote it on strong L3 and never neutral two-sided.
VEV_L3_ONLY = True
VEV_MIN_SPREAD = 4

def smile_iv(S: float, K: float, T: float) -> float:
    if S <= 0.0 or K <= 0.0 or T <= 0.0:
        return 0.235
    m = math.log(K / S) / math.sqrt(T)
    if -0.55 <= m <= 0.55:
        iv = CORE_A * m * m + CORE_B * m + CORE_C
    else:
        iv = GLOBAL_A * m * m + GLOBAL_B * m + GLOBAL_C
    return max(0.08, min(1.20, iv))


# =============================================================================
# Trader
# =============================================================================

class Trader:
    def __init__(self) -> None:
        self.diff_ema: Dict[str, float] = {sym: 0.0 for sym in VOUCHERS}
        self.abs_ema: Dict[str, float] = {sym: 0.0 for sym in VOUCHERS}
        self.ready: Dict[str, int] = {sym: 0 for sym in VOUCHERS}
        self.hp_ema: Optional[float] = None
        self.hp_var_ema: float = 0.0
        self.hp_ready: int = 0
        self.mr_ema: Dict[str, float] = {}
        self.mr_var: Dict[str, float] = {}
        self.mr_ready: Dict[str, int] = {}
        self.tick = 0
        self.debug: Dict[str, object] = {}

    # -------------------------------------------------------------------------
    # Persistence
    # -------------------------------------------------------------------------

    def _restore(self, trader_data: str) -> None:
        if not trader_data:
            return
        try:
            d = json.loads(trader_data)
            if isinstance(d.get("diff"), dict):
                for k, v in d["diff"].items():
                    if k in self.diff_ema and isinstance(v, (int, float)):
                        self.diff_ema[k] = float(v)
            if isinstance(d.get("abs"), dict):
                for k, v in d["abs"].items():
                    if k in self.abs_ema and isinstance(v, (int, float)):
                        self.abs_ema[k] = float(v)
            if isinstance(d.get("ready"), dict):
                for k, v in d["ready"].items():
                    if k in self.ready and isinstance(v, int):
                        self.ready[k] = int(v)
            if isinstance(d.get("hp_ema"), (int, float)):
                self.hp_ema = float(d["hp_ema"])
            if isinstance(d.get("hp_var"), (int, float)):
                self.hp_var_ema = max(0.0, float(d["hp_var"]))
            if isinstance(d.get("hp_ready"), int):
                self.hp_ready = int(d["hp_ready"])
            if isinstance(d.get("mr_ema"), dict):
                for k, v in d["mr_ema"].items():
                    if k in MR_HALFLIFE and isinstance(v, (int, float)):
                        self.mr_ema[k] = float(v)
            if isinstance(d.get("mr_var"), dict):
                for k, v in d["mr_var"].items():
                    if k in MR_HALFLIFE and isinstance(v, (int, float)):
                        self.mr_var[k] = max(0.0, float(v))
            if isinstance(d.get("mr_ready"), dict):
                for k, v in d["mr_ready"].items():
                    if k in MR_HALFLIFE and isinstance(v, int):
                        self.mr_ready[k] = int(v)
            if isinstance(d.get("tick"), int):
                self.tick = int(d["tick"])
        except Exception:
            pass

    def _persist(self) -> str:
        try:
            return json.dumps(
                {
                    "diff": self.diff_ema,
                    "abs": self.abs_ema,
                    "ready": self.ready,
                    "hp_ema": self.hp_ema,
                    "hp_var": self.hp_var_ema,
                    "hp_ready": self.hp_ready,
                    "mr_ema": self.mr_ema,
                    "mr_var": self.mr_var,
                    "mr_ready": self.mr_ready,
                    "tick": self.tick,
                },
                separators=(",", ":"),
            )
        except Exception:
            return ""

    # -------------------------------------------------------------------------
    # Required logger
    # -------------------------------------------------------------------------

    def _log_quotes(self, timestamp: int, result: dict) -> None:
        payload: dict[str, Any] = {"ts": int(timestamp), "quotes": {}}
        for symbol, orders in result.items():
            bids: list[dict] = []
            asks: list[dict] = []
            for order in orders:
                if order.quantity > 0:
                    bids.append({"p": int(order.price), "q": int(order.quantity)})
                elif order.quantity < 0:
                    asks.append({"p": int(order.price), "q": int(-order.quantity)})
            payload["quotes"][symbol] = {"bid": bids, "ask": asks}
        print(json.dumps(payload, separators=(",", ":")))


    # -------------------------------------------------------------------------
    # Order placement
    # -------------------------------------------------------------------------

    def _out_buy(self, result: Dict[str, List[Order]], sym: str) -> int:
        return sum(max(0, int(o.quantity)) for o in result.get(sym, []))

    def _out_sell(self, result: Dict[str, List[Order]], sym: str) -> int:
        return sum(max(0, -int(o.quantity)) for o in result.get(sym, []))

    def _place(
        self,
        result: Dict[str, List[Order]],
        state: TradingState,
        sym: str,
        price: int,
        qty: int,
    ) -> int:
        if sym not in POS_LIMIT or qty == 0:
            return 0
        limit = POS_LIMIT[sym]
        pos = int(state.position.get(sym, 0))
        if sym not in result:
            result[sym] = []

        if qty > 0:
            cap = limit - pos - self._out_buy(result, sym)
            q = min(int(qty), max(0, cap))
            if q <= 0:
                return 0
            result[sym].append(Order(sym, int(price), int(q)))
            return q

        cap = limit + pos - self._out_sell(result, sym)
        q = min(int(-qty), max(0, cap))
        if q <= 0:
            return 0
        result[sym].append(Order(sym, int(price), -int(q)))
        return -q

    # -------------------------------------------------------------------------
    # Strategy helpers
    # -------------------------------------------------------------------------

    def _tte(self, timestamp: int) -> float:
        days_left = BASE_TTE_DAYS - (timestamp / TICKS_PER_DAY)
        return max(days_left / DAYS_PER_YEAR, MIN_TTE_YEARS)

    def _update_option_state(self, sym: str, S: float, row: OrderDepth, timestamp: int) -> Optional[float]:
        mid = book_mid(row)
        if mid is None:
            return None
        K = STRIKES[sym]
        T = self._tte(timestamp)
        theo = bs_call(S, K, T, smile_iv(S, K, T))
        diff = mid - theo

        old = self.diff_ema.get(sym, 0.0)
        new = DIFF_ALPHA * diff + (1.0 - DIFF_ALPHA) * old
        self.diff_ema[sym] = new

        dev = abs(diff - new)
        self.abs_ema[sym] = ABS_ALPHA * dev + (1.0 - ABS_ALPHA) * self.abs_ema.get(sym, 0.0)
        self.ready[sym] = self.ready.get(sym, 0) + 1

        return theo + new

    def _passive_inside(
        self,
        result: Dict[str, List[Order]],
        state: TradingState,
        sym: str,
        min_spread: int,
        skip_adverse_l3: bool = True,
    ) -> None:
        od = state.order_depths.get(sym)
        if od is None:
            return
        bb = best_bid(od)
        ba = best_ask(od)
        sp = spread(od)
        if bb is None or ba is None or sp is None or sp < min_spread:
            return

        bid_px = int(bb + 1)
        ask_px = int(ba - 1)
        sig = l3_signal(od)

        do_bid = True
        do_ask = True
        if skip_adverse_l3 and sig != 0:
            # If price tends up, avoid selling. If price tends down, avoid buying.
            if sig > 0:
                do_ask = False
            elif sig < 0:
                do_bid = False

        if do_bid:
            self._place(result, state, sym, bid_px, 9999)
        if do_ask:
            self._place(result, state, sym, ask_px, -9999)

    def _alpha_from_half_life(self, half_life: float) -> float:
        hl = max(1.0, float(half_life))
        return 1.0 - math.exp(-math.log(2.0) / hl)

    def _update_hp_signal(self, mid: float) -> Tuple[Optional[float], float, Optional[float]]:
        alpha = 2.0 / (HP_EMA_WINDOW + 1.0)

        if self.hp_ema is None:
            self.hp_ema = mid
            self.hp_var_ema = 0.0
            self.hp_ready = 1
            return self.hp_ema, 0.0, None

        self.hp_ema = alpha * mid + (1.0 - alpha) * self.hp_ema
        dev = mid - self.hp_ema
        self.hp_var_ema = alpha * (dev * dev) + (1.0 - alpha) * self.hp_var_ema
        self.hp_ready += 1

        std = math.sqrt(max(self.hp_var_ema, HP_STD_FLOOR * HP_STD_FLOOR))
        if self.hp_ready < HP_EMA_WINDOW:
            return self.hp_ema, std, None
        return self.hp_ema, std, dev / std

    def _update_mr_state(self, sym: str, mid: float) -> Tuple[float, float, Optional[float]]:
        alpha = self._alpha_from_half_life(MR_HALFLIFE[sym])

        if sym not in self.mr_ema:
            self.mr_ema[sym] = mid
            self.mr_var[sym] = 0.0
            self.mr_ready[sym] = 1
            return mid, 0.0, None

        ema = alpha * mid + (1.0 - alpha) * self.mr_ema[sym]
        self.mr_ema[sym] = ema

        dev = mid - ema
        # Exponentially weighted variance around the live EMA mean.
        var = alpha * (dev * dev) + (1.0 - alpha) * self.mr_var.get(sym, 0.0)
        self.mr_var[sym] = var
        self.mr_ready[sym] = self.mr_ready.get(sym, 0) + 1

        std = math.sqrt(max(var, MR_STD_FLOOR[sym] * MR_STD_FLOOR[sym]))
        if self.mr_ready[sym] < MR_WARMUP[sym]:
            return ema, std, None
        return ema, std, dev / std

    def _mean_reversion_book(
        self,
        result: Dict[str, List[Order]],
        state: TradingState,
        sym: str,
    ) -> None:
        od = state.order_depths.get(sym)
        if od is None:
            return

        bb = best_bid(od)
        ba = best_ask(od)
        mid = book_mid(od)
        sp = spread(od)
        if bb is None or ba is None or mid is None or sp is None:
            return

        ema, std, zscore = self._update_mr_state(sym, mid)
        if zscore is None:
            return

        pos = int(state.position.get(sym, 0))
        limit = POS_LIMIT[sym]
        take_edge = MR_TAKE_Z[sym] * std
        fair = ema

        # Active take at larger z-score dislocations.
        if mid <= fair - take_edge:
            taken = 0
            for px in sorted(od.sell_orders.keys()):
                if px > fair - take_edge:
                    break
                room = limit - pos - self._out_buy(result, sym)
                avail = -int(od.sell_orders[px])
                qty = min(room, avail, MR_MAX_TAKE[sym] - taken)
                if qty <= 0:
                    break
                self._place(result, state, sym, int(px), qty)
                taken += qty
                if taken >= MR_MAX_TAKE[sym]:
                    break
        elif mid >= fair + take_edge:
            taken = 0
            for px in sorted(od.buy_orders.keys(), reverse=True):
                if px < fair + take_edge:
                    break
                room = limit + pos - self._out_sell(result, sym)
                avail = int(od.buy_orders[px])
                qty = min(room, avail, MR_MAX_TAKE[sym] - taken)
                if qty <= 0:
                    break
                self._place(result, state, sym, int(px), -qty)
                taken += qty
                if taken >= MR_MAX_TAKE[sym]:
                    break

        # Passive quotes around EMA so fills can unwind closer to the mean.
        if sp < MR_MIN_SPREAD[sym]:
            return

        eff_pos = pos + self._out_buy(result, sym) - self._out_sell(result, sym)
        skew = MR_INV_SKEW[sym] * std * eff_pos / limit
        bid_target = fair - MR_MAKE_Z[sym] * std - skew
        ask_target = fair + MR_MAKE_Z[sym] * std - skew

        bid_px = min(int(math.floor(bid_target)), int(bb + 1))
        ask_px = max(int(math.ceil(ask_target)), int(ba - 1))

        if bid_px >= ask_px:
            return

        bid_room = limit - eff_pos
        ask_room = limit + eff_pos
        bid_qty = min(MR_MAX_MAKE[sym], max(0, bid_room))
        ask_qty = min(MR_MAX_MAKE[sym] + max(0, eff_pos), max(0, ask_room))

        if bid_qty > 0 and bid_px < ba:
            self._place(result, state, sym, bid_px, bid_qty)
        if ask_qty > 0 and ask_px > bb:
            self._place(result, state, sym, ask_px, -ask_qty)

        self.debug[sym] = [
            round(mid, 2),
            round(fair, 2),
            round(std, 2),
            round(zscore, 2),
            eff_pos,
        ]

    # -------------------------------------------------------------------------
    # Product strategies
    # -------------------------------------------------------------------------

    def _trade_hp(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        od = state.order_depths.get(HP)
        if od is None:
            return

        bb = best_bid(od)
        ba = best_ask(od)
        mid = book_mid(od)
        if bb is None or ba is None or mid is None:
            return

        ema, std, zscore = self._update_hp_signal(mid)
        if ema is None or zscore is None:
            return

        if zscore <= -HP_Z_THRESHOLD:
            self._place(result, state, HP, int(ba), 9999)
            self.debug[HP] = ["buy", round(mid, 2), round(ema, 2), round(std, 2), round(zscore, 2)]
        elif zscore >= HP_Z_THRESHOLD:
            self._place(result, state, HP, int(bb), -9999)
            self.debug[HP] = ["sell", round(mid, 2), round(ema, 2), round(std, 2), round(zscore, 2)]

    def _trade_deep_itm(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        # VEV_4000 has wide ~21-tick L1 spread plus real flow, so run the same
        # mean-reversion book as the underlying (delta ≈ 1).
        self._mean_reversion_book(result, state, "VEV_4000")
        # VEV_4500 has no real flow but cheap to keep optional passive quote.
        self._passive_inside(result, state, "VEV_4500", DEEP_ITM_MIN_SPREAD["VEV_4500"], True)

    def _trade_underlying_l3(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        self._mean_reversion_book(result, state, UNDERLYING)

    def _trade_iv_scalp(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        und = state.order_depths.get(UNDERLYING)
        if und is None:
            return
        S = book_mid(und)
        if S is None:
            return

        for sym in ACTIVE_IV:
            od = state.order_depths.get(sym)
            if od is None:
                continue
            bb = best_bid(od)
            ba = best_ask(od)
            if bb is None or ba is None:
                continue

            fair = self._update_option_state(sym, S, od, state.timestamp)
            if fair is None or self.ready.get(sym, 0) < 25:
                continue

            # Frankfurt-style condition:
            # sell if visible bid is above normalized fair.
            # buy if visible ask is below normalized fair.
            sell_edge = float(bb) - fair
            buy_edge = fair - float(ba)

            # Do not buy OTM strikes against the mostly informed sell-flow trap.
            if sym in SKIP_BID_OPTIONS:
                buy_edge = -999.0

            threshold = IV_TAKE_EDGE[sym]
            if self.abs_ema.get(sym, 0.0) < MIN_SWITCH[sym]:
                threshold += 0.20

            # Only one active side per tick, full available size.
            if sell_edge >= threshold and sell_edge >= buy_edge:
                self._place(result, state, sym, int(bb), -9999)
                self.debug[sym] = ["sell", round(sell_edge, 2), round(fair, 2)]
            elif buy_edge >= threshold:
                self._place(result, state, sym, int(ba), 9999)
                self.debug[sym] = ["buy", round(buy_edge, 2), round(fair, 2)]

    def _quote_safe_floor_options(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        # These were mostly 0/1 floor products. Quote full size, but only at the extreme floor.
        for sym in ["VEV_6000", "VEV_6500"]:
            od = state.order_depths.get(sym)
            if od is None:
                continue
            # Buying at 0 is free optionality, selling at 1 is okay if already long.
            self._place(result, state, sym, 0, 9999)
            if state.position.get(sym, 0) > 0:
                self._place(result, state, sym, 1, -9999)

    def _trade_short_premium(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        # OTM strikes consistently trade above Black-Scholes fair. Sell at the
        # visible bid when bb >> theo (capture overpriced premium), buy back at
        # ask when ba <= theo + small (lock in mean-reverted profit).
        und = state.order_depths.get(UNDERLYING)
        if und is None:
            return
        S = book_mid(und)
        if S is None:
            return
        T = self._tte(state.timestamp)
        for sym in SHORT_PREMIUM:
            od = state.order_depths.get(sym)
            if od is None:
                continue
            bb = best_bid(od)
            ba = best_ask(od)
            if bb is None or ba is None:
                continue
            K = STRIKES[sym]
            theo = bs_call(S, K, T, smile_iv(S, K, T))
            sell_edge = float(bb) - theo
            buy_back_edge = theo + 1.0 - float(ba)  # ba <= theo + 1 → close

            pos = int(state.position.get(sym, 0))
            cap = SHORT_PREM_CAP[sym]

            # Open / add to short when bid is well above fair.
            if sell_edge >= SHORT_PREM_EDGE[sym]:
                sell_room = cap + pos
                if sell_room > 0:
                    self._place(result, state, sym, int(bb), -min(sell_room, 9999))
                    continue

            # Close short when premium has reverted close to fair.
            if pos < 0 and buy_back_edge >= 0:
                self._place(result, state, sym, int(ba), -pos)

    # -------------------------------------------------------------------------
    # Main
    # -------------------------------------------------------------------------

    def run(self, state: TradingState):
        self._restore(state.traderData)

        result: Dict[str, List[Order]] = {}
        self.debug = {}

        # Order matters. First active option taking, then passive products.
        self._trade_iv_scalp(result, state)
        self._trade_short_premium(result, state)
        self._trade_hp(result, state)
        self._trade_deep_itm(result, state)
        self._trade_underlying_l3(result, state)
        self._quote_safe_floor_options(result, state)

        self.tick += 1
        trader_data = self._persist()
        conversions = 0

        self._log_quotes(state.timestamp, result)
        return result, conversions, trader_data