from datamodel import OrderDepth, TradingState, Order
from typing import Dict, List, Tuple, Optional
import json
import math
import json
from typing import Any

from datamodel import Listing, Observation, Order, OrderDepth, ProsperityEncoder, Symbol, Trade, TradingState


class Logger:
    def __init__(self) -> None:
        self.logs = ""
        self.max_log_length = 3750

    def print(self, *objects: Any, sep: str = " ", end: str = "\n") -> None:
        self.logs += sep.join(map(str, objects)) + end

    def flush(self, state: TradingState, orders: dict[Symbol, list[Order]], conversions: int, trader_data: str) -> None:
        base_length = len(
            self.to_json(
                [
                    self.compress_state(state, ""),
                    self.compress_orders(orders),
                    conversions,
                    "",
                    "",
                ]
            )
        )

        # We truncate state.traderData, trader_data, and self.logs to the same max. length to fit the log limit
        max_item_length = (self.max_log_length - base_length) // 3

        print(
            self.to_json(
                [
                    self.compress_state(state, self.truncate(state.traderData, max_item_length)),
                    self.compress_orders(orders),
                    conversions,
                    self.truncate(trader_data, max_item_length),
                    self.truncate(self.logs, max_item_length),
                ]
            )
        )

        self.logs = ""

    def compress_state(self, state: TradingState, trader_data: str) -> list[Any]:
        return [
            state.timestamp,
            trader_data,
            self.compress_listings(state.listings),
            self.compress_order_depths(state.order_depths),
            self.compress_trades(state.own_trades),
            self.compress_trades(state.market_trades),
            state.position,
            self.compress_observations(state.observations),
        ]

    def compress_listings(self, listings: dict[Symbol, Listing]) -> list[list[Any]]:
        compressed = []
        for listing in listings.values():
            compressed.append([listing.symbol, listing.product, listing.denomination])

        return compressed

    def compress_order_depths(self, order_depths: dict[Symbol, OrderDepth]) -> dict[Symbol, list[Any]]:
        compressed = {}
        for symbol, order_depth in order_depths.items():
            compressed[symbol] = [order_depth.buy_orders, order_depth.sell_orders]

        return compressed

    def compress_trades(self, trades: dict[Symbol, list[Trade]]) -> list[list[Any]]:
        compressed = []
        for arr in trades.values():
            for trade in arr:
                compressed.append(
                    [
                        trade.symbol,
                        trade.price,
                        trade.quantity,
                        trade.buyer,
                        trade.seller,
                        trade.timestamp,
                    ]
                )

        return compressed

    def compress_observations(self, observations: Observation) -> list[Any]:
        conversion_observations = {}
        for product, observation in observations.conversionObservations.items():
            conversion_observations[product] = [
                observation.bidPrice,
                observation.askPrice,
                observation.transportFees,
                observation.exportTariff,
                observation.importTariff,
                observation.sugarPrice,
                observation.sunlightIndex,
            ]

        return [observations.plainValueObservations, conversion_observations]

    def compress_orders(self, orders: dict[Symbol, list[Order]]) -> list[list[Any]]:
        compressed = []
        for arr in orders.values():
            for order in arr:
                compressed.append([order.symbol, order.price, order.quantity])

        return compressed

    def to_json(self, value: Any) -> str:
        return json.dumps(value, cls=ProsperityEncoder, separators=(",", ":"))

    def truncate(self, value: str, max_length: int) -> str:
        lo, hi = 0, min(len(value), max_length)
        out = ""

        while lo <= hi:
            mid = (lo + hi) // 2

            candidate = value[:mid]
            if len(candidate) < len(value):
                candidate += "..."

            encoded_candidate = json.dumps(candidate)

            if len(encoded_candidate) <= max_length:
                out = candidate
                lo = mid + 1
            else:
                hi = mid - 1

        return out


logger = Logger()

class Trader:
    POSITION_LIMITS = {
        "EMERALDS": 80,
        "TOMATOES": 80,
    }

    EMERALDS_FAIR = 10000

    MM_LAYER_1_SIZE = 20
    MM_LAYER_2_SIZE = 10

    EM_TAKE_EDGE_SMALL = 1
    EM_TAKE_EDGE_BIG = 2
    EM_MAX_SAFE_TAKE = 15
    EM_SOFT_LIMIT = 32
    EM_HARD_SKEW_START = 55

    def run(self, state: TradingState):
        result: Dict[str, List[Order]] = {}
        memory = self.load_memory(state.traderData)
        conversions = 0
        trader_data = ""

        for product, order_depth in state.order_depths.items():
            if not order_depth.buy_orders or not order_depth.sell_orders:
                continue

            if product == "EMERALDS":
                result[product] = self.trade_emeralds(state, product, order_depth)
            elif product == "TOMATOES":
                result[product] = self.trade_tomatoes(state, product, order_depth, memory)

        logger.flush(state, result, conversions, trader_data)
        return result, 0, json.dumps(memory)

    def load_memory(self, trader_data: str):
        default = {}
        if not trader_data:
            return default
        try:
            memory = json.loads(trader_data)
        except Exception:
            return default
        return memory

    def get_best_bid_ask(self, order_depth: OrderDepth):
        if not order_depth.buy_orders or not order_depth.sell_orders:
            return None, None, None, None

        best_bid = max(order_depth.buy_orders.keys())
        best_ask = min(order_depth.sell_orders.keys())
        best_bid_vol = order_depth.buy_orders[best_bid]
        best_ask_vol = -order_depth.sell_orders[best_ask]
        return best_bid, best_bid_vol, best_ask, best_ask_vol

    def inventory_skew_ticks(self, pos: int, soft_limit: int, hard_start: int) -> int:
        a = abs(pos)
        if a < soft_limit:
            return 0
        if a < hard_start:
            return 1
        return 2

    def safe_take_size(self, displayed_volume: int, max_safe_take: int) -> int:
        return min(displayed_volume, max_safe_take)

    def add_order_if_valid(self, orders: List[Order], product: str, price: int, qty: int) -> None:
        if qty != 0:
            orders.append(Order(product, int(price), int(qty)))

    def passive_price_inside(
        self,
        best_bid: int,
        best_ask: int,
        fair_float: float,
        pos: int,
        soft_limit: int,
        hard_start: int,
    ) -> Tuple[int, int]:
        fair_floor = math.floor(fair_float)
        fair_ceil = math.ceil(fair_float)
        spread = best_ask - best_bid

        if spread >= 3:
            bid = best_bid + 1
            ask = best_ask - 1
        elif spread == 2:
            inside = best_bid + 1

            if pos > 0:
                bid = best_bid
                ask = inside
            elif pos < 0:
                bid = inside
                ask = best_ask
            else:
                if inside <= fair_float:
                    bid = inside
                    ask = best_ask
                else:
                    bid = best_bid
                    ask = inside
        else:
            bid = best_bid
            ask = best_ask

        skew = self.inventory_skew_ticks(pos, soft_limit, hard_start)

        if pos > 0:
            bid -= skew
            ask -= skew
        elif pos < 0:
            bid += skew
            ask += skew

        bid = min(bid, fair_floor)
        ask = max(ask, fair_ceil)

        if bid >= ask:
            if pos > 0:
                bid = min(best_bid, fair_floor)
                ask = fair_ceil
            elif pos < 0:
                bid = fair_floor
                ask = max(best_ask, fair_ceil)
            else:
                bid = min(best_bid, fair_floor)
                ask = max(best_ask, fair_ceil)

        return int(bid), int(ask)

    def take_orders(
        self,
        product: str,
        fair_float: float,
        pos: int,
        limit: int,
        buy_book: Dict[int, int],
        sell_book: Dict[int, int],
        small_edge: int,
        big_edge: int,
        max_safe_take: int,
    ) -> Tuple[List[Order], int, int]:
        orders: List[Order] = []
        buy_taken = 0
        sell_taken = 0

        for ask in sorted(sell_book.keys()):
            displayed = -sell_book[ask]
            if displayed <= 0:
                continue

            edge = fair_float - ask
            if edge < small_edge:
                break

            if displayed > max_safe_take and edge < big_edge:
                continue

            available = self.safe_take_size(displayed, max_safe_take if edge < big_edge else displayed)
            quantity = min(available, limit - pos - buy_taken)
            if quantity <= 0:
                break

            orders.append(Order(product, ask, quantity))
            buy_taken += quantity

        for bid in sorted(buy_book.keys(), reverse=True):
            displayed = buy_book[bid]
            if displayed <= 0:
                continue

            edge = bid - fair_float
            if edge < small_edge:
                break

            if displayed > max_safe_take and edge < big_edge:
                continue

            available = self.safe_take_size(displayed, max_safe_take if edge < big_edge else displayed)
            quantity = min(available, limit + pos - sell_taken)
            if quantity <= 0:
                break

            orders.append(Order(product, bid, -quantity))
            sell_taken += quantity

        return orders, buy_taken, sell_taken

    def clear_orders_at_fair(
        self,
        product: str,
        fair_float: float,
        pos: int,
        limit: int,
        buy_book: Dict[int, int],
        sell_book: Dict[int, int],
        buy_taken: int,
        sell_taken: int,
    ) -> Tuple[List[Order], int, int]:
        orders: List[Order] = []
        pos_after_take = pos + buy_taken - sell_taken
        fair_floor = math.floor(fair_float)
        fair_ceil = math.ceil(fair_float)

        if pos_after_take > 0:
            clearable = sum(v for p, v in buy_book.items() if p >= fair_ceil)
            quantity = min(clearable, pos_after_take, limit + pos - sell_taken)
            if quantity > 0:
                orders.append(Order(product, fair_ceil, -quantity))
                sell_taken += quantity

        elif pos_after_take < 0:
            clearable = sum(-v for p, v in sell_book.items() if p <= fair_floor)
            quantity = min(clearable, -pos_after_take, limit - pos - buy_taken)
            if quantity > 0:
                orders.append(Order(product, fair_floor, quantity))
                buy_taken += quantity

        return orders, buy_taken, sell_taken

    def market_make_orders(
        self,
        product: str,
        fair_float: float,
        pos_est: int,
        pos: int,
        limit: int,
        buy_taken: int,
        sell_taken: int,
        best_bid: int,
        best_ask: int,
        soft_limit: int,
        hard_start: int,
    ) -> List[Order]:
        orders: List[Order] = []

        bid1, ask1 = self.passive_price_inside(
            best_bid, best_ask, fair_float, pos_est, soft_limit, hard_start
        )

        fair_floor = math.floor(fair_float)
        fair_ceil = math.ceil(fair_float)
        bid2 = min(bid1 - 1, fair_floor)
        ask2 = max(ask1 + 1, fair_ceil)

        buy_capacity = limit - pos - buy_taken
        sell_capacity = limit + pos - sell_taken

        if pos_est > 45:
            buy1 = min(4, buy_capacity)
            buy2 = 0
            sell1 = min(28, sell_capacity)
            sell2 = min(12, max(0, sell_capacity - sell1))
        elif pos_est > 20:
            buy1 = min(8, buy_capacity)
            buy2 = 0
            sell1 = min(24, sell_capacity)
            sell2 = min(10, max(0, sell_capacity - sell1))
        elif pos_est < -45:
            buy1 = min(28, buy_capacity)
            buy2 = min(12, max(0, buy_capacity - buy1))
            sell1 = min(4, sell_capacity)
            sell2 = 0
        elif pos_est < -20:
            buy1 = min(24, buy_capacity)
            buy2 = min(10, max(0, buy_capacity - buy1))
            sell1 = min(8, sell_capacity)
            sell2 = 0
        else:
            buy1 = min(self.MM_LAYER_1_SIZE, buy_capacity)
            buy2 = min(self.MM_LAYER_2_SIZE, max(0, buy_capacity - buy1))
            sell1 = min(self.MM_LAYER_1_SIZE, sell_capacity)
            sell2 = min(self.MM_LAYER_2_SIZE, max(0, sell_capacity - sell1))

        self.add_order_if_valid(orders, product, bid1, buy1)
        if bid2 < bid1:
            self.add_order_if_valid(orders, product, bid2, buy2)

        self.add_order_if_valid(orders, product, ask1, -sell1)
        if ask2 > ask1:
            self.add_order_if_valid(orders, product, ask2, -sell2)

        return orders

    #  EMERALDS

    def trade_emeralds(self, state: TradingState, product: str, order_depth: OrderDepth) -> List[Order]:
        pos = state.position.get(product, 0)
        limit = self.POSITION_LIMITS[product]
        fair_float = float(self.EMERALDS_FAIR)

        buy_book = dict(order_depth.buy_orders)
        sell_book = dict(order_depth.sell_orders)

        take_orders, buy_taken, sell_taken = self.take_orders(
            product, fair_float, pos, limit, buy_book, sell_book,
            self.EM_TAKE_EDGE_SMALL, self.EM_TAKE_EDGE_BIG, self.EM_MAX_SAFE_TAKE
        )

        clear_orders, buy_taken, sell_taken = self.clear_orders_at_fair(
            product, fair_float, pos, limit, buy_book, sell_book, buy_taken, sell_taken
        )

        pos_est = pos + buy_taken - sell_taken
        best_bid, _, best_ask, _ = self.get_best_bid_ask(order_depth)

        make_orders = self.market_make_orders(
            product, fair_float, pos_est, pos, limit, buy_taken, sell_taken,
            best_bid, best_ask, self.EM_SOFT_LIMIT, self.EM_HARD_SKEW_START
        )

        return take_orders + clear_orders + make_orders

    #  TOMATOES
    def detect_tomato_spike(self, buy_book: Dict[int, int], sell_book: Dict[int, int]) -> int:
        bid_has_l3 = len(buy_book) >= 3
        ask_has_l3 = len(sell_book) >= 3

        if bid_has_l3 and not ask_has_l3:
            return 1   # spike up
        if ask_has_l3 and not bid_has_l3:
            return -1  # spike down
        return 0


    def add_tomato_spike_unwind(
        self,
        orders: List[Order],
        memory: dict,
        product: str,
        best_bid: int,
        best_ask: int,
        pos: int,
        buy_taken: int,
        sell_taken: int,
        limit: int,
    ) -> Tuple[int, int]:
        spike_state = memory.get("tomato_spike_state", 0)
        spike_entry_price = memory.get("tomato_spike_entry_price")

        pos_after_take = pos + buy_taken - sell_taken

        if spike_state == -1:
            # currently long from spike down, unwind by selling once book normalizes upward
            if pos_after_take > 0 and spike_entry_price is not None and best_bid >= spike_entry_price + 0:
                size = min(pos_after_take, limit + pos - sell_taken)
                if size > 0:
                    orders.append(Order(product, best_bid, -size))
                    sell_taken += size
                    memory["tomato_spike_state"] = 0
                    memory["tomato_spike_entry_price"] = None

        elif spike_state == 1:
            # currently short from spike up, unwind by buying once book normalizes downward
            if pos_after_take < 0 and spike_entry_price is not None and best_ask <= spike_entry_price + 1:
                size = min(-pos_after_take, limit - pos - buy_taken)
                if size > 0:
                    orders.append(Order(product, best_ask, size))
                    buy_taken += size
                    memory["tomato_spike_state"] = 0
                    memory["tomato_spike_entry_price"] = None

        return buy_taken, sell_taken


    def trade_tomatoes(self, state: TradingState, product: str, order_depth: OrderDepth, memory: dict) -> List[Order]:
        pos = state.position.get(product, 0)
        limit = self.POSITION_LIMITS[product]

        buy_book = dict(order_depth.buy_orders)
        sell_book = dict(order_depth.sell_orders)

        best_bid = max(buy_book.keys())
        best_ask = min(sell_book.keys())

        worst_bid = min(buy_book.keys())
        worst_ask = max(sell_book.keys())
        base_fair = (worst_bid + worst_ask) / 2.0
        micro_fair = (best_bid + best_ask) / 2.0
        fair = (1.0 - 0.0) * base_fair + 0.0 * micro_fair

        orders: List[Order] = []
        buy_taken = 0
        sell_taken = 0

        spike_qty_up = 8
        spike_qty_down = 0
        spike_signal = self.detect_tomato_spike(buy_book, sell_book)

        current_spike_state = memory.get("tomato_spike_state", 0)

        # 1. spike entry
        if current_spike_state == 0:
            if spike_signal == 1:
                # spike up -> sell immediately at best bid
                available = buy_book.get(best_bid, 0)
                size = min(spike_qty_up, available, limit + pos - sell_taken)
                if size > 0:
                    orders.append(Order(product, best_bid, -size))
                    sell_taken += size
                    memory["tomato_spike_state"] = 1
                    memory["tomato_spike_entry_price"] = best_bid

            elif spike_signal == -1:
                available = -sell_book.get(best_ask, 0)
                should_down = (fair - best_ask) >= 0.0
                if should_down:
                    size = min(spike_qty_down, available, limit - pos - buy_taken)
                    if size > 0:
                        orders.append(Order(product, best_ask, size))
                        buy_taken += size
                        memory["tomato_spike_state"] = -1
                        memory["tomato_spike_entry_price"] = best_ask


        # 2. existing fair-based taking
        for ask in sorted(sell_book.keys()):
            raw_amount = sell_book[ask]
            displayed = -raw_amount
            if displayed <= 0:
                continue

            should_take = False
            buy_edge = 0.5
            if pos >= 50:
                buy_edge = buy_edge + 1.0
            if pos <= -50:
                buy_edge = buy_edge - 0.75
            if ask < fair - buy_edge:
                should_take = True
            elif abs(ask - fair) < 1 and pos < 0 and abs(pos - raw_amount) < abs(pos):
                should_take = True

            if not should_take:
                continue

            size = min(displayed, limit - pos - buy_taken)
            if size <= 0:
                continue

            orders.append(Order(product, ask, size))
            buy_taken += size

        for bid in sorted(buy_book.keys(), reverse=True):
            raw_amount = buy_book[bid]
            displayed = raw_amount
            if displayed <= 0:
                continue

            should_take = False
            sell_edge = 1.75
            if pos >= 50:
                sell_edge = sell_edge - 0.5
            if pos <= -50:
                sell_edge = sell_edge + 1.25
            if bid > fair + sell_edge:
                should_take = True
            elif abs(bid - fair) < 1 and pos > 0 and abs(pos - raw_amount) < abs(pos):
                should_take = True

            if not should_take:
                continue

            size = min(displayed, limit + pos - sell_taken)
            if size <= 0:
                continue

            orders.append(Order(product, bid, -size))
            sell_taken += size

        # 3. unwind spike position only after some normalization
        buy_taken, sell_taken = self.add_tomato_spike_unwind(
            orders, memory, product, best_bid, best_ask, pos, buy_taken, sell_taken, limit
        )

        # 4. existing market making
        fair_floor = math.floor(fair)
        fair_ceil = math.ceil(fair)

        best_bid_outside = None
        for b in sorted(buy_book.keys(), reverse=True):
            if b < fair:
                best_bid_outside = b
                break

        best_ask_outside = None
        for a in sorted(sell_book.keys()):
            if a > fair:
                best_ask_outside = a
                break

        buy_price = fair_floor + (-7)
        sell_price = fair_ceil + 3

        if best_ask_outside is not None and best_bid_outside is not None:
            if best_ask_outside - 1 > fair:
                sell_price = best_ask_outside - 1
            if best_bid_outside + 1 < fair:
                buy_price = best_bid_outside + 1

        max_buy = limit - pos - buy_taken
        max_sell = limit + pos - sell_taken

        if not (pos > 0 and float(buy_price) == fair):
            if max_buy > 0:
                orders.append(Order(product, int(buy_price), max_buy))

        if not (pos < 0 and float(sell_price) == fair):
            if max_sell > 0:
                orders.append(Order(product, int(sell_price), -max_sell))

        return orders