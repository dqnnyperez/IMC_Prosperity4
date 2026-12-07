from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional, Tuple

from datamodel import Order, OrderDepth, TradingState


POSITION_LIMIT = 10
IMB_GATE = 0.35
UNWIND_AT = 9

PEBBLES_LEGS = ["PEBBLES_XS", "PEBBLES_S", "PEBBLES_M", "PEBBLES_L", "PEBBLES_XL"]
PEBBLES_TARGET = 50_000
PEBBLES_BASKET_THRESHOLD = 8.0
PEBBLES_LEG_CHANGE = 4.0
PEBBLES_TRADABLE_LEGS = {"PEBBLES_XL"}

DISABLED_PRODUCTS = {"PANEL_1X2", "SLEEP_POD_LAMB_WOOL"}


def best_bid_ask(order_depth: OrderDepth) -> Tuple[Optional[int], Optional[int]]:
    if not order_depth.buy_orders or not order_depth.sell_orders:
        return None, None
    return max(order_depth.buy_orders), min(order_depth.sell_orders)


def top_imbalance(order_depth: OrderDepth, best_bid: int, best_ask: int) -> float:
    bv = order_depth.buy_orders.get(best_bid, 0)
    av = abs(order_depth.sell_orders.get(best_ask, 0))
    tot = bv + av
    if tot == 0:
        return 0.0
    return (bv - av) / tot


class Trader:
    def __init__(self) -> None:
        self.peb_prev_mid: Dict[str, float] = {}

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

    def _load(self, blob: str) -> None:
        if not blob:
            return
        try:
            data = json.loads(blob)
        except Exception:
            return
        self.peb_prev_mid = {k: float(v) for k, v in data.get("ppm", {}).items()}

    def _dump(self) -> str:
        return json.dumps({"ppm": self.peb_prev_mid}, separators=(",", ":"))

    def _pebbles_jumper(
        self,
        state: TradingState,
        positions: Dict[str, int],
    ) -> Dict[str, List[Order]]:
        depths = {p: state.order_depths.get(p) for p in PEBBLES_LEGS}
        mids: Dict[str, float] = {}
        for p, d in depths.items():
            if d is None:
                return {}
            bb, ba = best_bid_ask(d)
            if bb is None or ba is None:
                return {}
            mids[p] = (bb + ba) / 2.0

        residual = sum(mids[p] for p in PEBBLES_LEGS) - PEBBLES_TARGET

        jumper: Optional[str] = None
        if abs(residual) >= PEBBLES_BASKET_THRESHOLD:
            best_change = 0.0
            for p in PEBBLES_LEGS:
                prev = self.peb_prev_mid.get(p)
                if prev is None:
                    continue
                change = mids[p] - prev
                if residual > 0 and change > best_change:
                    best_change = change
                    jumper = p
                elif residual < 0 and change < best_change:
                    best_change = change
                    jumper = p
            if jumper is not None and abs(best_change) < PEBBLES_LEG_CHANGE:
                jumper = None
            if jumper is not None and jumper not in PEBBLES_TRADABLE_LEGS:
                jumper = None
            if jumper is not None and abs(best_change) < 0.5 * abs(residual):
                jumper = None

        for p, m in mids.items():
            self.peb_prev_mid[p] = m

        orders: Dict[str, List[Order]] = {}
        if jumper is not None:
            depth = state.order_depths[jumper]
            fair = PEBBLES_TARGET - sum(mids[q] for q in PEBBLES_LEGS if q != jumper)
            pos = positions.get(jumper, 0)
            leg_orders: List[Order] = []
            if residual < 0:
                # Basket undershoots, jumper is below fair → buy it.
                room = POSITION_LIMIT - pos
                for ask in sorted(depth.sell_orders):
                    if ask >= fair or room <= 0:
                        break
                    take = min(room, abs(depth.sell_orders[ask]))
                    if take <= 0:
                        break
                    leg_orders.append(Order(jumper, ask, take))
                    room -= take
            else:
                # Basket overshoots, jumper is above fair → sell it.
                room = POSITION_LIMIT + pos
                for bid in sorted(depth.buy_orders, reverse=True):
                    if bid <= fair or room <= 0:
                        break
                    take = min(room, depth.buy_orders[bid])
                    if take <= 0:
                        break
                    leg_orders.append(Order(jumper, bid, -take))
                    room -= take
            if leg_orders:
                orders[jumper] = leg_orders

        return orders

    def run(self, state: TradingState):
        self._load(state.traderData)
        result: Dict[str, List[Order]] = {}
        positions = {p: state.position.get(p, 0) for p in state.order_depths}

        result.update(self._pebbles_jumper(state, positions))

        for product, order_depth in state.order_depths.items():
            if product in result:
                continue
            if product in DISABLED_PRODUCTS:
                continue

            best_bid, best_ask = best_bid_ask(order_depth)
            if best_bid is None or best_ask is None or best_bid >= best_ask:
                continue

            spread = best_ask - best_bid
            if spread > 1:
                bid_px = best_bid + 1
                ask_px = best_ask - 1
            else:
                bid_px = best_bid
                ask_px = best_ask

            position = positions.get(product, 0)
            buy_qty = POSITION_LIMIT - position
            sell_qty = POSITION_LIMIT + position

            imb = top_imbalance(order_depth, best_bid, best_ask)
            if imb > IMB_GATE:
                sell_qty = 0
            elif imb < -IMB_GATE:
                buy_qty = 0

            if position >= UNWIND_AT:
                buy_qty = 0
            elif position <= -UNWIND_AT:
                sell_qty = 0

            orders: List[Order] = []
            if buy_qty > 0:
                orders.append(Order(product, bid_px, buy_qty))
            if sell_qty > 0:
                orders.append(Order(product, ask_px, -sell_qty))

            if orders:
                result[product] = orders

        self._log_quotes(state.timestamp, result)
        return result, 0, self._dump()