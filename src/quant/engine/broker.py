"""Single-session market orders. The broker receives opening data only."""

from dataclasses import dataclass, field
from decimal import Decimal
from math import isfinite, sqrt

import pandas as pd

from .costs import money


@dataclass(frozen=True)
class Settings:
    capital: float = 500000
    max_weight: float = 1
    max_turnover: float = 2
    buffer: float = 0.005
    adv_days: int = 20
    participation: float = 0.01
    spread_bps: float = 5
    impact_bps: float = 20
    warmup: int = 0
    rebalance_every: int = 1
    blocked: frozenset = field(default_factory=frozenset)
    floor_bonus: bool = False
    rebalance_band: float = 0

    def __post_init__(self):
        if type(self.floor_bonus) is not bool:
            raise ValueError("Invalid floor_bonus")
        for k in ("adv_days", "warmup", "rebalance_every"):
            n = getattr(self, k)
            if type(n) is not int or n < int(k != "warmup"):
                raise ValueError(f"Invalid {k}")
        if not (
            0 < self.max_weight <= 1
            and 0 < self.max_turnover <= 2
            and 0 <= self.buffer < 1
            and 0 < self.participation <= 1
            and 0 <= self.rebalance_band <= 1
        ):
            raise ValueError(
                "Invalid position, turnover, buffer or participation limit"
            )
        if not (
            isfinite(self.capital)
            and self.capital >= 0.01
            and min(self.spread_bps, self.impact_bps) >= 0
            and self.spread_bps + self.impact_bps < 10000
        ):
            raise ValueError("Invalid capital or slippage")


@dataclass(frozen=True)
class OpenPriceSlippage:
    spread_bps: float
    impact_bps: float

    def __call__(self, opening, side, qty, adv):
        bps = self.spread_bps + self.impact_bps * sqrt(qty / adv)
        offset = Decimal(str(bps)) / 10000
        return money(opening * (1 + offset if side == "buy" else 1 - offset))


@dataclass(frozen=True)
class Order:
    date: pd.Timestamp
    symbol: str
    side: str
    qty: int
    adv: float


@dataclass(frozen=True)
class Rejection:
    date: pd.Timestamp
    symbol: str
    side: str
    qty: int
    reason: str


def plan(snapshot, targets, prices, adv, settings):
    """Scale gross requested turnover pro rata before rounding down."""
    if (
        not set(targets) <= prices.keys()
        or any(not isfinite(w) or w < 0 for w in targets.values())
        or sum(Decimal(str(w)) for w in targets.values()) > 1
    ):
        raise ValueError(
            "Expected long-only weights summing to at most one in the current universe"
        )
    deltas = {}
    for s in sorted(set(targets) | snapshot.positions.keys()):
        weight = min(targets.get(s, 0), settings.max_weight)
        target = snapshot.nav * Decimal(str(weight))
        held = snapshot.positions.get(s, 0)
        if settings.rebalance_band and held and weight > 0:
            # Compare close values before share rounding. Never block a hard limit.
            value = held * prices[s]
            if value <= snapshot.nav * Decimal(str(settings.max_weight)) and abs(
                value - target
            ) <= snapshot.nav * Decimal(str(settings.rebalance_band)):
                continue
        desired = int(target / prices[s])
        delta = desired - held
        if delta:
            deltas[s] = delta
    gross = sum(abs(q) * prices[s] for s, q in deltas.items())
    limit = snapshot.nav * Decimal(str(settings.max_turnover))
    scale = min(Decimal(1), limit / gross) if gross else Decimal(1)
    orders = []
    for s, delta in deltas.items():
        qty = int(abs(delta) * scale)
        if qty:
            orders.append(
                Order(
                    snapshot.date, s, "buy" if delta > 0 else "sell", qty, adv.get(s, 0)
                )
            )
    return sorted(orders, key=lambda o: o.side == "buy")


class Broker:
    def __init__(self, portfolio, settings, costs, slippage):
        self.book = portfolio
        self.cfg = settings
        self.costs = costs
        self.slippage = slippage
        self.rejected: list[Rejection] = []

    def execute(self, day, orders, opens, ratios):
        charged = set()
        reserve = self.book.cash * Decimal(str(self.cfg.buffer))
        for order in orders:
            self._execute_one(day, order, opens, ratios, charged, reserve)

    def _execute_one(self, day, order, opens, ratios, charged, reserve):
        symbol, side = order.symbol, order.side
        ratio = ratios.get(symbol, Decimal(1))
        requested = int(order.qty * ratio)
        adv = order.adv * float(ratio)
        opening = opens.get(symbol)

        def reject(qty, reason):
            self.rejected.append(Rejection(day, symbol, side, qty, reason))

        if opening is None or not opening.is_finite() or opening <= 0:
            reject(requested, "missing_open")
            return
        if (day, symbol) in self.cfg.blocked:
            reject(requested, "blocked")
            return
        qty = min(requested, int(adv * self.cfg.participation))
        if qty < requested:
            reject(requested - qty, "participation" if adv else "no_adv")
        if not qty:
            return

        def quote(n):
            price = self.slippage(opening, side, n, adv)
            if not price.is_finite() or price <= 0:
                raise ValueError("Invalid execution price")
            fees = self.costs.charges(
                day.date(), side, money(price * n), dp_paid=symbol in charged
            )
            return price, fees

        price, fees = quote(qty)
        if side == "buy":
            # Opening gaps, fees and size-dependent impact change affordability.
            budget = self.book.cash - reserve
            if price * qty + fees.total > budget:
                lo, hi = 0, qty
                while lo + 1 < hi:
                    mid = (lo + hi) // 2
                    p, f = quote(mid)
                    if p * mid + f.total <= budget:
                        lo = mid
                    else:
                        hi = mid
                reject(qty - lo, "cash")
                qty = lo
                if not qty:
                    return
                price, fees = quote(qty)

        else:
            if price * qty + self.book.cash < fees.total:
                reject(qty, "cash")
                return
            charged.add(symbol)
        self.book.trade(
            day, symbol, side, qty, price, fees, money(abs(price - opening) * qty)
        )
