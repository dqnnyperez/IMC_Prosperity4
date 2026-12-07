from __future__ import annotations

import json
import math
from typing import Any

from datamodel import Order, OrderDepth, Symbol, TradingState


class Trader:
    POSITION_LIMITS: dict[str, int] = {
        "ASH_COATED_OSMIUM": 80,
        "INTARIAN_PEPPER_ROOT": 80,
    }

    ACO_ANCHOR = 10_000.0
    ACO_MICRO_WEIGHT = 0.55
    ACO_FADE = 0.45
    ACO_W_VWAP = 0.20
    ACO_INV_SKEW_K = 2.5
    ACO_INV_SKEW_THRESHOLD = 5
    ACO_MARGIN = 1

    IPR_SLOPE = 0.0010

    STATE_PREV_ACO = "aco_prev"
    STATE_IPR_T0 = "ipr_t0"
    STATE_IPR_M0 = "ipr_m0"
    
    def bid(self) -> int:
        return 350

    def _mid_price(self, depth: OrderDepth) -> float | None:
        if not depth.buy_orders or not depth.sell_orders:
            return None
        return (max(depth.buy_orders.keys()) + min(depth.sell_orders.keys())) / 2.0

    def _microprice(self, depth: OrderDepth) -> float | None:
        if not depth.buy_orders or not depth.sell_orders:
            return None
        bb = max(depth.buy_orders.keys())
        aa = min(depth.sell_orders.keys())
        qb = depth.buy_orders[bb]
        qs = -depth.sell_orders[aa]
        if qb <= 0 or qs <= 0:
            return (bb + aa) / 2.0
        return (aa * qb + bb * qs) / (qb + qs)

    def _vwap_mid_3(self, depth: OrderDepth) -> float | None:
        if not depth.buy_orders or not depth.sell_orders:
            return None
        bid_prices = sorted(depth.buy_orders.keys(), reverse=True)[:3]
        ask_prices = sorted(depth.sell_orders.keys())[:3]
        bid_not = 0.0
        bid_qty = 0.0
        for p in bid_prices:
            q = float(max(0, depth.buy_orders[p]))
            bid_not += p * q
            bid_qty += q
        ask_not = 0.0
        ask_qty = 0.0
        for p in ask_prices:
            q = float(max(0, -depth.sell_orders[p]))
            ask_not += p * q
            ask_qty += q
        if bid_qty <= 0 or ask_qty <= 0:
            return None
        return (bid_not / bid_qty + ask_not / ask_qty) / 2.0

    def _aco_fair_price(
        self,
        depth: OrderDepth,
        position: int,
        limit: int,
        prev_base: float | None,
    ) -> tuple[float | None, float | None]:
        micro = self._microprice(depth)
        base = micro if micro is not None else self._mid_price(depth)
        if base is None:
            return None, None

        # Temporal fade: smooth out rapid changes
        if isinstance(prev_base, (int, float)):
            dyn = base - self.ACO_FADE * (base - float(prev_base))
        else:
            dyn = base

        # Anchor blend
        fair = (1.0 - self.ACO_MICRO_WEIGHT) * self.ACO_ANCHOR + self.ACO_MICRO_WEIGHT * dyn

        # VWAP depth correction
        mid = self._mid_price(depth)
        if mid is not None:
            vwap_mid = self._vwap_mid_3(depth)
            if vwap_mid is not None:
                fair -= self.ACO_W_VWAP * (mid - vwap_mid)

        # Inventory skew: active once position exceeds threshold
        if abs(position) >= self.ACO_INV_SKEW_THRESHOLD:
            fair -= self.ACO_INV_SKEW_K * (float(position) / float(limit))

        return fair, base

    def _mm_orders(
        self,
        symbol: Symbol,
        depth: OrderDepth,
        position: int,
        limit: int,
        fair: float,
        quote_margin: int,
    ) -> list[Order]:
        buy_levels = sorted(depth.buy_orders.items(), key=lambda x: x[0], reverse=True)
        sell_levels = sorted(depth.sell_orders.items(), key=lambda x: x[0])
        if not buy_levels or not sell_levels:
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

        # Take cheap asks
        for price, volume in sell_levels:
            if to_buy <= 0:
                break
            if price <= max_buy_price:
                qty = min(to_buy, -volume)
                if qty > 0:
                    orders.append(Order(symbol, price, qty))
                    to_buy -= qty

        # Passive bid
        if to_buy > 0:
            bid_price = min(max_buy_price, buy_levels[0][0] + 1)
            orders.append(Order(symbol, bid_price, to_buy))

        # Take expensive bids
        for price, volume in buy_levels:
            if to_sell <= 0:
                break
            if price >= min_sell_price:
                qty = min(to_sell, volume)
                if qty > 0:
                    orders.append(Order(symbol, price, -qty))
                    to_sell -= qty

        # Passive ask
        if to_sell > 0:
            ask_price = max(min_sell_price, sell_levels[0][0] - 1)
            orders.append(Order(symbol, ask_price, -to_sell))

        return orders

    def _aco_spike_orders(
        self, symbol: Symbol, depth: OrderDepth, position: int, limit: int
    ) -> list[Order]:
        # When only one side is visible, provide the missing side using anchor fair
        fair = self.ACO_ANCHOR
        if abs(position) >= self.ACO_INV_SKEW_THRESHOLD:
            fair -= self.ACO_INV_SKEW_K * (float(position) / float(limit))

        m = max(1, self.ACO_MARGIN)
        if fair % 1 == 0:
            max_buy_price = int(fair) - m
            min_sell_price = int(fair) + m
        else:
            max_buy_price = math.floor(fair) - (m - 1)
            min_sell_price = math.ceil(fair) + (m - 1)

        to_buy = limit - position
        to_sell = limit + position
        orders: list[Order] = []

        # Take cheap asks if available
        if depth.sell_orders:
            for price in sorted(depth.sell_orders.keys()):
                if to_buy <= 0 or price > max_buy_price:
                    break
                qty = min(to_buy, -depth.sell_orders[price])
                if qty > 0:
                    orders.append(Order(symbol, price, qty))
                    to_buy -= qty

        # Take expensive bids if available
        if depth.buy_orders:
            for price in sorted(depth.buy_orders.keys(), reverse=True):
                if to_sell <= 0 or price < min_sell_price:
                    break
                qty = min(to_sell, depth.buy_orders[price])
                if qty > 0:
                    orders.append(Order(symbol, price, -qty))
                    to_sell -= qty

        # Place passive orders for remaining capacity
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
        self,
        depth: OrderDepth,
        position: int,
        limit: int,
        trend_fair: float,
    ) -> list[Order]:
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

    def run(self, state: TradingState) -> tuple[dict[Symbol, list[Order]], int, str]:
        result: dict[Symbol, list[Order]] = {}
        conversions = 0

        # Load persisted state
        data: dict[str, Any] = {}
        if state.traderData:
            try:
                raw = json.loads(state.traderData)
                if isinstance(raw, dict):
                    data = raw
            except json.JSONDecodeError:
                data = {}

        # IPR: capture initial mid for trend estimation
        ipr_depth = state.order_depths.get("INTARIAN_PEPPER_ROOT")
        ipr_mid = self._mid_price(ipr_depth) if ipr_depth else None
        if self.STATE_IPR_T0 not in data and ipr_mid is not None:
            data[self.STATE_IPR_T0] = int(state.timestamp)
            data[self.STATE_IPR_M0] = float(ipr_mid)

        for symbol, depth in state.order_depths.items():
            if symbol not in self.POSITION_LIMITS:
                continue
            if not depth.buy_orders and not depth.sell_orders:
                continue

            pos = state.position.get(symbol, 0)
            lim = self.POSITION_LIMITS[symbol]

            if symbol == "ASH_COATED_OSMIUM":
                if depth.buy_orders and depth.sell_orders:
                    fair, base = self._aco_fair_price(
                        depth, pos, lim, data.get(self.STATE_PREV_ACO)
                    )
                    if fair is None or base is None:
                        continue
                    data[self.STATE_PREV_ACO] = base
                    result[symbol] = self._mm_orders(
                        symbol, depth, pos, lim, fair, self.ACO_MARGIN
                    )
                else:
                    result[symbol] = self._aco_spike_orders(symbol, depth, pos, lim)
                continue

            # INTARIAN_PEPPER_ROOT: trend-following accumulation
            t0 = data.get(self.STATE_IPR_T0)
            m0 = data.get(self.STATE_IPR_M0)
            if not isinstance(t0, (int, float)) or not isinstance(m0, (int, float)):
                mid = self._mid_price(depth)
                if mid is not None:
                    result[symbol] = self._mm_orders(symbol, depth, pos, lim, mid, 1)
                continue

            trend_fair = float(m0) + self.IPR_SLOPE * (float(state.timestamp) - float(t0))
            result[symbol] = self._ipr_build(depth, pos, lim, trend_fair)

        trader_data = json.dumps(data, separators=(",", ":")) if data else ""
        self._log_quotes(state.timestamp, result)
        return result, conversions, trader_data