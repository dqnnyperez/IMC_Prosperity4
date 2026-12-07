from datamodel import Order, OrderDepth, Trade, TradingState
from typing import Any, Dict, List, Optional
import json


HP = "HYDROGEL_PACK"
UNDERLYING = "VELVETFRUIT_EXTRACT"
FLOOR_OPTIONS = ("VEV_6000", "VEV_6500")
TREND_PRODUCTS = (
    UNDERLYING,
    "VEV_4000",
    "VEV_4500",
    "VEV_5000",
    "VEV_5100",
    "VEV_5200",
    "VEV_5300",
    "VEV_5400",
    "VEV_5500",
)

POSITION_LIMITS = {
    HP: 200,
    UNDERLYING: 200,
    "VEV_4000": 300,
    "VEV_4500": 300,
    "VEV_5000": 300,
    "VEV_5100": 300,
    "VEV_5200": 300,
    "VEV_5300": 300,
    "VEV_5400": 300,
    "VEV_5500": 300,
    "VEV_6000": 300,
    "VEV_6500": 300,
}

REGIME_SIZE = {
    UNDERLYING: 200,
    "VEV_4000": 300,
    "VEV_4500": 300,
    "VEV_5000": 300,
    "VEV_5100": 300,
    "VEV_5200": 300,
    "VEV_5300": 300,
    "VEV_5400": 300,
    "VEV_5500": 300,
}

OPEN_HIGH = 5285.0
OPEN_LOW = 5275.0
BASE_FRACTION = 0.00
CONFIRMED_FRACTION = 1.00
CONFIRM_MOVE = 10.0
FULL_AFTER = 20000
FAST_CLIP = 16
SLOW_CLIP = 24
HP_FLOW_TARGET = 0
HP_FLOW_BUY_LEVEL = 9950.0
HP_FLOW_SELL_LEVEL = 10050.0
HP_PASSIVE_CLIP = 2
HP_SIGNAL_THRESHOLD = 12.0
VFE_FLOW_UNIT = 2.5

VFE_TRADER_WEIGHTS = {
    "Mark 14": 1.0,
    "Mark 01": 1.0,
    "Mark 55": -0.85,
    "Mark 67": 0.35,
    "Mark 22": -0.35,
}


def best_bid(depth: OrderDepth) -> Optional[int]:
    return max(depth.buy_orders) if depth.buy_orders else None


def best_ask(depth: OrderDepth) -> Optional[int]:
    return min(depth.sell_orders) if depth.sell_orders else None


def worst_bid(depth: OrderDepth) -> Optional[int]:
    return min(depth.buy_orders) if depth.buy_orders else None


def worst_ask(depth: OrderDepth) -> Optional[int]:
    return max(depth.sell_orders) if depth.sell_orders else None


def mid_price(depth: OrderDepth) -> Optional[float]:
    bid = best_bid(depth)
    ask = best_ask(depth)
    if bid is None or ask is None:
        return None
    return 0.5 * (bid + ask)


class Trader:
    def __init__(self) -> None:
        self.last_timestamp: Optional[int] = None
        self.open_vfe: Optional[float] = None
        self.regime = 0
        self.vfe_fraction = 0.0
        self.vfe_flow = 0.0
        self.hp_flow = 0.0

    def _restore(self, trader_data: str) -> None:
        if not trader_data:
            return
        try:
            data = json.loads(trader_data)
            ts = data.get("ts")
            self.last_timestamp = int(ts) if isinstance(ts, int) else None
            open_vfe = data.get("open")
            self.open_vfe = float(open_vfe) if isinstance(open_vfe, (int, float)) else None
            self.regime = int(data.get("regime", 0))
            self.vfe_fraction = float(data.get("frac", 0.0))
            self.vfe_flow = float(data.get("vflow", 0.0))
            self.hp_flow = float(data.get("hpflow", 0.0))
        except Exception:
            self.last_timestamp = None
            self.open_vfe = None
            self.regime = 0
            self.vfe_fraction = 0.0
            self.vfe_flow = 0.0
            self.hp_flow = 0.0

    def _persist(self, timestamp: int) -> str:
        return json.dumps(
            {
                "ts": int(timestamp),
                "open": self.open_vfe,
                "regime": self.regime,
                "frac": round(self.vfe_fraction, 4),
                "vflow": round(self.vfe_flow, 4),
                "hpflow": round(self.hp_flow, 4),
            },
            separators=(",", ":"),
        )

    def _decay(self, timestamp: int) -> None:
        if self.last_timestamp is None:
            return
        steps = max(0.0, (timestamp - self.last_timestamp) / 100.0)
        self.vfe_flow *= 0.988 ** steps
        self.hp_flow *= 0.982 ** steps
        if abs(self.vfe_flow) < 0.05:
            self.vfe_flow = 0.0
        if abs(self.hp_flow) < 0.05:
            self.hp_flow = 0.0

    def _update_regime(self, state: TradingState) -> None:
        if self.open_vfe is not None:
            return
        depth = state.order_depths.get(UNDERLYING)
        if depth is None:
            return
        mid = mid_price(depth)
        if mid is None:
            return
        self.open_vfe = mid
        if mid >= OPEN_HIGH:
            self.regime = -1
            self.vfe_fraction = BASE_FRACTION
        elif mid <= OPEN_LOW:
            self.regime = 1
            self.vfe_fraction = BASE_FRACTION
        else:
            self.regime = 0
            self.vfe_fraction = 0.0

    def _update_flow_signals(self, state: TradingState) -> None:
        for trade in state.market_trades.get(UNDERLYING, []):
            if trade.buyer == "SUBMISSION" or trade.seller == "SUBMISSION":
                continue
            qty = int(trade.quantity)
            buyer_weight = VFE_TRADER_WEIGHTS.get(str(trade.buyer), 0.0)
            seller_weight = VFE_TRADER_WEIGHTS.get(str(trade.seller), 0.0)
            self.vfe_flow += buyer_weight * qty
            self.vfe_flow -= seller_weight * qty

        for trade in state.market_trades.get(HP, []):
            if trade.buyer == "SUBMISSION" or trade.seller == "SUBMISSION":
                continue
            qty = int(trade.quantity)
            if trade.buyer == "Mark 14" or trade.seller == "Mark 38":
                self.hp_flow += qty
            if trade.seller == "Mark 14" or trade.buyer == "Mark 38":
                self.hp_flow -= qty

        self.vfe_flow = max(-50.0, min(50.0, self.vfe_flow))
        self.hp_flow = max(-35.0, min(35.0, self.hp_flow))

    def _out_buy(self, orders: Dict[str, List[Order]], symbol: str) -> int:
        return sum(max(0, int(order.quantity)) for order in orders.get(symbol, []))

    def _out_sell(self, orders: Dict[str, List[Order]], symbol: str) -> int:
        return sum(max(0, -int(order.quantity)) for order in orders.get(symbol, []))

    def _place(
        self,
        result: Dict[str, List[Order]],
        state: TradingState,
        symbol: str,
        price: int,
        quantity: int,
    ) -> int:
        if quantity == 0:
            return 0
        limit = POSITION_LIMITS[symbol]
        position = int(state.position.get(symbol, 0))
        result.setdefault(symbol, [])
        if quantity > 0:
            room = limit - position - self._out_buy(result, symbol)
            qty = min(int(quantity), max(0, room))
            if qty <= 0:
                return 0
            result[symbol].append(Order(symbol, int(price), qty))
            return qty

        room = limit + position - self._out_sell(result, symbol)
        qty = min(int(-quantity), max(0, room))
        if qty <= 0:
            return 0
        result[symbol].append(Order(symbol, int(price), -qty))
        return -qty

    def _move_to_target(
        self,
        result: Dict[str, List[Order]],
        state: TradingState,
        symbol: str,
        target: int,
        max_clip: int,
    ) -> None:
        depth = state.order_depths.get(symbol)
        if depth is None:
            return
        position = int(state.position.get(symbol, 0))
        diff = int(target) - position
        if diff > 0:
            px = worst_ask(depth)
            if px is not None:
                self._place(result, state, symbol, int(px), min(max_clip, diff))
        elif diff < 0:
            px = worst_bid(depth)
            if px is not None:
                self._place(result, state, symbol, int(px), -min(max_clip, -diff))

    def _regime_fraction(self, state: TradingState) -> float:
        if self.regime == 0 or self.open_vfe is None:
            return 0.0
        target_fraction = BASE_FRACTION
        depth = state.order_depths.get(UNDERLYING)
        if depth is None:
            self.vfe_fraction = max(self.vfe_fraction, target_fraction)
            return self.vfe_fraction
        mid = mid_price(depth)
        if mid is None:
            self.vfe_fraction = max(self.vfe_fraction, target_fraction)
            return self.vfe_fraction
        move = mid - self.open_vfe
        favorable = self.regime * move
        if favorable >= CONFIRM_MOVE or state.timestamp >= FULL_AFTER:
            target_fraction = CONFIRMED_FRACTION
        self.vfe_fraction = max(self.vfe_fraction, target_fraction)
        return self.vfe_fraction

    def _trade_vfe_complex(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        if self.regime == 0:
            target = int(max(-100, min(100, round(VFE_FLOW_UNIT * self.vfe_flow))))
            self._move_to_target(result, state, UNDERLYING, target, SLOW_CLIP)
            return

        frac = self._regime_fraction(state)
        raw_flow_boost = int(max(-25, min(25, round(VFE_FLOW_UNIT * self.vfe_flow))))
        flow_boost = raw_flow_boost if raw_flow_boost * self.regime > 0 else 0
        for symbol in TREND_PRODUCTS:
            size = REGIME_SIZE[symbol]
            target = int(round(self.regime * size * frac))
            if symbol == UNDERLYING:
                target += flow_boost
                target = max(-POSITION_LIMITS[symbol], min(POSITION_LIMITS[symbol], target))
            clip = FAST_CLIP if frac >= CONFIRMED_FRACTION else SLOW_CLIP
            self._move_to_target(result, state, symbol, target, clip)

    def _trade_hydrogel(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        depth = state.order_depths.get(HP)
        if depth is None:
            return
        mid = mid_price(depth)
        if mid is None:
            return

        target = 0
        if mid >= 10055.0:
            target = -200
        elif HP_FLOW_TARGET > 0 and mid >= HP_FLOW_SELL_LEVEL and self.hp_flow <= -HP_SIGNAL_THRESHOLD:
            target = -HP_FLOW_TARGET
        elif mid <= 9945.0:
            target = 200
        elif HP_FLOW_TARGET > 0 and mid <= HP_FLOW_BUY_LEVEL and self.hp_flow >= HP_SIGNAL_THRESHOLD:
            target = HP_FLOW_TARGET
        elif 9985.0 <= mid <= 10020.0:
            target = 0
        else:
            target = int(state.position.get(HP, 0))

        target = max(-POSITION_LIMITS[HP], min(POSITION_LIMITS[HP], target))
        self._move_to_target(result, state, HP, target, 80)

        bid = best_bid(depth)
        ask = best_ask(depth)
        position = int(state.position.get(HP, 0))
        signal_cap = min(90, int(abs(self.hp_flow) * 3.0))
        if signal_cap <= 0:
            return
        if self.hp_flow >= HP_SIGNAL_THRESHOLD and bid is not None:
            qty = min(HP_PASSIVE_CLIP, max(0, signal_cap - position))
            if qty > 0:
                self._place(result, state, HP, int(bid) + 1, qty)
        elif self.hp_flow <= -HP_SIGNAL_THRESHOLD and ask is not None:
            qty = min(HP_PASSIVE_CLIP, max(0, signal_cap + position))
            if qty > 0:
                self._place(result, state, HP, int(ask) - 1, -qty)

    def _quote_floor_options(self, result: Dict[str, List[Order]], state: TradingState) -> None:
        for symbol in FLOOR_OPTIONS:
            if symbol not in state.order_depths:
                continue
            self._place(result, state, symbol, 0, 300)
            if int(state.position.get(symbol, 0)) > 0:
                self._place(result, state, symbol, 1, -300)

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

    def run(self, state: TradingState):
        self._restore(state.traderData)
        self._decay(state.timestamp)
        self._update_regime(state)
        self._update_flow_signals(state)

        result: Dict[str, List[Order]] = {}
        self._trade_vfe_complex(result, state)
        self._trade_hydrogel(result, state)
        self._quote_floor_options(result, state)

        conversions = 0
        trader_data = self._persist(state.timestamp)
        self._log_quotes(state.timestamp, result)
        return result, conversions, trader_data