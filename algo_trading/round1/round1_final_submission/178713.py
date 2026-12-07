from __future__ import annotations

import json
import math
from typing import Any

from datamodel import Order, OrderDepth, Symbol, TradingState

"""
trader-kl-v7: squeeze optimizations on top of v5

Two targeted improvements over v5 (10,134.75):

1. IPR build: only take the cheapest ask level each tick (skip expensive
   level 2+ asks). Saves ~100 on entry spread. Passive bid at
   ceil(trend_fair) catches any NPC taker sells for cheap fills.

2. ACO: quote on one-sided book ticks (86 ticks v5 skipped entirely).
   Uses anchor as fair when one side is missing, still places passive
   bid/ask to capture NPC taker flow on those ticks.
"""

POSITION_LIMITS: dict[str, int] = {
    "ASH_COATED_OSMIUM": 80,
    "INTARIAN_PEPPER_ROOT": 80,
}

ACO_ANCHOR = 10_000.0
ACO_MICRO_WEIGHT = 0.40
ACO_FADE = 0.30
ACO_INV_SKEW_K = 1.8
ACO_INV_SKEW_MIN_ABS_POS = 10
ACO_MARGIN = 1

IPR_SLOPE = 0.0010

STATE_PREV_ACO = "aco_prev"
STATE_IPR_T0 = "ipr_t0"
STATE_IPR_M0 = "ipr_m0"


def _mid_price(depth: OrderDepth) -> float | None:
    if not depth.buy_orders or not depth.sell_orders:
        return None
    return (max(depth.buy_orders.keys()) + min(depth.sell_orders.keys())) / 2.0


def _microprice(depth: OrderDepth) -> float | None:
    if not depth.buy_orders or not depth.sell_orders:
        return None
    bb = max(depth.buy_orders.keys())
    aa = min(depth.sell_orders.keys())
    qb = depth.buy_orders[bb]
    qs = -depth.sell_orders[aa]
    if qb <= 0 or qs <= 0:
        return (bb + aa) / 2.0
    return (aa * qb + bb * qs) / (qb + qs)


def _mm_orders(
    symbol: Symbol,
    depth: OrderDepth,
    position: int,
    limit: int,
    fair: float,
    quote_margin: int,
) -> list[Order]:
    buy_orders = sorted(depth.buy_orders.items(), key=lambda x: x[0], reverse=True)
    sell_orders = sorted(depth.sell_orders.items(), key=lambda x: x[0])
    if not buy_orders or not sell_orders:
        return []

    m = max(1, quote_margin)
    if fair % 1 == 0:
        max_buy_price = int(fair) - m
        min_sell_price = int(fair) + m
    else:
        max_buy_price = math.floor(fair) - (m - 1)
        min_sell_price = math.ceil(fair) + (m - 1)

    to_buy = limit - position
    to_sell = limit + position
    orders: list[Order] = []

    for price, volume in sell_orders:
        if to_buy <= 0:
            break
        if price <= max_buy_price:
            qty = min(to_buy, -volume)
            if qty > 0:
                orders.append(Order(symbol, price, qty))
                to_buy -= qty

    if to_buy > 0:
        bid_price = min(max_buy_price, buy_orders[0][0] + 1)
        orders.append(Order(symbol, bid_price, to_buy))

    for price, volume in buy_orders:
        if to_sell <= 0:
            break
        if price >= min_sell_price:
            qty = min(to_sell, volume)
            if qty > 0:
                orders.append(Order(symbol, price, -qty))
                to_sell -= qty

    if to_sell > 0:
        ask_price = max(min_sell_price, sell_orders[0][0] - 1)
        orders.append(Order(symbol, ask_price, -to_sell))

    return orders


def _aco_onesided_orders(
    symbol: Symbol,
    depth: OrderDepth,
    position: int,
    limit: int,
    fair: float,
) -> list[Order]:
    """Handle ACO when one side of the book is missing."""
    m = max(1, ACO_MARGIN)
    if fair % 1 == 0:
        max_buy_price = int(fair) - m
        min_sell_price = int(fair) + m
    else:
        max_buy_price = math.floor(fair) - (m - 1)
        min_sell_price = math.ceil(fair) + (m - 1)

    to_buy = limit - position
    to_sell = limit + position
    orders: list[Order] = []

    if depth.sell_orders:
        for price in sorted(depth.sell_orders.keys()):
            if to_buy <= 0 or price > max_buy_price:
                break
            qty = min(to_buy, -depth.sell_orders[price])
            if qty > 0:
                orders.append(Order(symbol, price, qty))
                to_buy -= qty

    if depth.buy_orders:
        for price in sorted(depth.buy_orders.keys(), reverse=True):
            if to_sell <= 0 or price < min_sell_price:
                break
            qty = min(to_sell, depth.buy_orders[price])
            if qty > 0:
                orders.append(Order(symbol, price, -qty))
                to_sell -= qty

    if to_buy > 0:
        if depth.buy_orders:
            bid_price = min(max_buy_price, max(depth.buy_orders.keys()) + 1)
        else:
            bid_price = max_buy_price
        orders.append(Order(symbol, bid_price, to_buy))

    if to_sell > 0:
        if depth.sell_orders:
            ask_price = max(min_sell_price, min(depth.sell_orders.keys()) - 1)
        else:
            ask_price = min_sell_price
        orders.append(Order(symbol, ask_price, -to_sell))

    return orders


def _ipr_build(
    depth: OrderDepth,
    position: int,
    limit: int,
    trend_fair: float,
) -> list[Order]:
    """Build to max long taking only the cheapest ask level each tick."""
    room = limit - position
    if room <= 0:
        return []

    orders: list[Order] = []
    sell_levels = sorted(depth.sell_orders.items(), key=lambda x: x[0])
    buy_levels = sorted(depth.buy_orders.items(), key=lambda x: x[0], reverse=True)

    max_price = int(math.ceil(trend_fair)) + 20
    if sell_levels:
        best_price, best_neg_vol = sell_levels[0]
        if best_price <= max_price:
            qty = min(room, -best_neg_vol)
            if qty > 0:
                orders.append(Order("INTARIAN_PEPPER_ROOT", best_price, qty))
                room -= qty

    if room > 0:
        if buy_levels:
            passive_bid = max(buy_levels[0][0] + 1, int(math.ceil(trend_fair)))
        else:
            passive_bid = int(math.ceil(trend_fair))
        orders.append(Order("INTARIAN_PEPPER_ROOT", passive_bid, room))

    return orders


class Trader:
    def bid(self) -> int:
        return 0

    def run(self, state: TradingState) -> tuple[dict[Symbol, list[Order]], int, str]:
        result: dict[Symbol, list[Order]] = {}
        conversions = 0

        data: dict[str, Any] = {}
        if state.traderData:
            try:
                raw = json.loads(state.traderData)
                if isinstance(raw, dict):
                    data = raw
            except json.JSONDecodeError:
                data = {}

        ipr_depth = state.order_depths.get("INTARIAN_PEPPER_ROOT")
        ipr_mid = _mid_price(ipr_depth) if ipr_depth else None
        if STATE_IPR_T0 not in data and ipr_mid is not None:
            data[STATE_IPR_T0] = int(state.timestamp)
            data[STATE_IPR_M0] = float(ipr_mid)

        for symbol, depth in state.order_depths.items():
            if symbol not in POSITION_LIMITS:
                continue
            if not depth.buy_orders and not depth.sell_orders:
                continue

            pos = state.position.get(symbol, 0)
            lim = POSITION_LIMITS[symbol]

            if symbol == "ASH_COATED_OSMIUM":
                if depth.buy_orders and depth.sell_orders:
                    micro = _microprice(depth)
                    base = micro if micro is not None else _mid_price(depth)
                    if base is None:
                        continue

                    prev = data.get(STATE_PREV_ACO)
                    if isinstance(prev, (int, float)):
                        dyn = base - ACO_FADE * (base - float(prev))
                    else:
                        dyn = base
                    fair = (1.0 - ACO_MICRO_WEIGHT) * ACO_ANCHOR + ACO_MICRO_WEIGHT * dyn

                    if abs(pos) >= ACO_INV_SKEW_MIN_ABS_POS:
                        fair -= ACO_INV_SKEW_K * (float(pos) / float(lim))

                    data[STATE_PREV_ACO] = base
                    result[symbol] = _mm_orders(symbol, depth, pos, lim, fair, ACO_MARGIN)
                else:
                    fair = ACO_ANCHOR
                    if abs(pos) >= ACO_INV_SKEW_MIN_ABS_POS:
                        fair -= ACO_INV_SKEW_K * (float(pos) / float(lim))
                    result[symbol] = _aco_onesided_orders(symbol, depth, pos, lim, fair)
                continue

            # ── INTARIAN_PEPPER_ROOT ──
            t0 = data.get(STATE_IPR_T0)
            m0 = data.get(STATE_IPR_M0)
            if not isinstance(t0, (int, float)) or not isinstance(m0, (int, float)):
                mid = _mid_price(depth)
                if mid is not None:
                    result[symbol] = _mm_orders(symbol, depth, pos, lim, mid, 1)
                continue

            trend_fair = float(m0) + IPR_SLOPE * (float(state.timestamp) - float(t0))
            result[symbol] = _ipr_build(depth, pos, lim, trend_fair)

        trader_data = json.dumps(data, separators=(",", ":")) if data else ""
        return result, conversions, trader_data