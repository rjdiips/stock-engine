"""FIFO basis includes entry fees. Exit fees are allocated on disposal."""

from collections import defaultdict, deque
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd

from .costs import ZERO, Charges, money


@dataclass
class Lot:
    opened: pd.Timestamp
    qty: Decimal
    basis: Decimal
    stt: Decimal = ZERO


@dataclass(frozen=True)
class Disposal:
    symbol: str
    opened: pd.Timestamp
    sold: pd.Timestamp
    qty: Decimal
    basis: Decimal
    proceeds: Decimal
    pnl: Decimal
    stt: Decimal = ZERO


@dataclass(frozen=True)
class Split:
    date: pd.Timestamp
    symbol: str
    ratio: Decimal
    before: int
    after: int


@dataclass(frozen=True)
class Entry:
    date: pd.Timestamp
    symbol: str
    side: str
    qty: int
    price: Decimal
    gross: Decimal
    fees: Charges
    slippage: Decimal
    net_cash_flow: Decimal


@dataclass(frozen=True)
class Daily:
    date: pd.Timestamp
    cash: Decimal
    unsettled: Decimal
    positions: dict[str, int]
    nav: Decimal
    exposure: Decimal
    turnover: Decimal
    fees: Decimal
    slippage: Decimal
    rights_value: Decimal = ZERO


class Portfolio:
    def __init__(self, capital):
        self.cash = money(capital)
        self.unsettled = ZERO
        self.lots = defaultdict(deque)
        self.ledger: list[Entry] = []
        self.closed: list[Disposal] = []

    def quantity(self, symbol):
        return int(sum(lot.qty for lot in self.lots.get(symbol, ())))

    def average_cost(self, symbol):
        qty = self.quantity(symbol)
        return sum(lot.basis for lot in self.lots[symbol]) / qty if qty else ZERO

    def settle(self):
        self.cash += self.unsettled
        self.unsettled = ZERO

    def split(self, symbol, ratio, *, floor_bonus=False):
        before = self.quantity(symbol)
        entitlement = before * ratio
        if floor_bonus and ratio > 1 and entitlement % 1:
            # Ignore float conversion noise on recurring ratios such as 4/3.
            after = int(entitlement + Decimal("1e-10"))
            # Scale FIFO lots proportionally, retaining all basis. Cumulative
            # allocation ensures the final sum equals the whole-share award.
            original = allocated = ZERO
            for lot in self.lots[symbol]:
                original += lot.qty
                cumulative = original * after / before
                lot.qty = cumulative - allocated
                allocated = cumulative
            return
        if ratio <= 0 or entitlement % 1:
            raise ValueError(f"Invalid split or fractional entitlement for {symbol}")
        for lot in self.lots.get(symbol, ()):
            lot.qty *= ratio

    def dividend(self, day, symbol, per_share):
        qty = self.quantity(symbol)
        if qty:
            gross = money(per_share * qty)
            self.cash += gross
            self.ledger.append(
                Entry(
                    day,
                    symbol,
                    "dividend",
                    qty,
                    per_share,
                    gross,
                    Charges(),
                    ZERO,
                    gross,
                )
            )

    def sell_rights(self, day, symbol, qty, price, fees, slippage):
        gross = money(price * qty)
        flow = gross - fees.total
        if flow < 0:
            raise ValueError("Rights fees exceed proceeds")
        self.unsettled += flow
        self.ledger.append(
            Entry(day, symbol, "rights_sale", qty, price, gross, fees, slippage, flow)
        )
        return flow

    def trade(self, day, symbol, side, qty, price, fees, slippage):
        gross = money(price * qty)
        if side == "buy":
            debit = gross + fees.total
            if debit > self.cash:
                raise ValueError("Insufficient settled cash")
            self.cash -= debit
            self.lots[symbol].append(Lot(day, Decimal(qty), debit, fees.stt))
            flow = -debit
        else:
            if qty > self.quantity(symbol):
                raise ValueError("Short sales prohibited")
            flow = gross - fees.total
            # Small sales may cost more than their proceeds.
            self.cash += min(flow, ZERO)
            self.unsettled += max(flow, ZERO)
            self._dispose(day, symbol, Decimal(qty), flow, fees.stt)
        self.ledger.append(
            Entry(day, symbol, side, qty, price, gross, fees, slippage, flow)
        )

    def _dispose(self, day, symbol, remaining, net, sale_stt):
        lots = self.lots[symbol]
        while remaining:
            lot = lots[0]
            take = min(remaining, lot.qty)
            # Allocate from the remainder so no paisa disappears on rounding.
            basis = money(lot.basis * take / lot.qty)
            proceeds = money(net * take / remaining)
            entry_stt = money(lot.stt * take / lot.qty)
            exit_stt = money(sale_stt * take / remaining)
            lot.stt -= entry_stt
            sale_stt -= exit_stt
            self.closed.append(
                Disposal(
                    symbol,
                    lot.opened,
                    day,
                    take,
                    basis,
                    proceeds,
                    proceeds - basis,
                    entry_stt + exit_stt,
                )
            )
            lot.qty -= take
            lot.basis -= basis
            net -= proceeds
            remaining -= take
            if not lot.qty:
                lots.popleft()
        if not lots:
            del self.lots[symbol]

    def mark(self, day, prices, first_entry, rights_value=ZERO):
        positions = {symbol: self.quantity(symbol) for symbol in self.lots}
        value = sum((money(prices[s] * q) for s, q in positions.items()), ZERO)
        value += rights_value
        nav = self.cash + self.unsettled + value
        trades = self.ledger[first_entry:]
        turnover = sum((x.gross for x in trades if x.side != "dividend"), ZERO)
        return Daily(
            day,
            self.cash,
            self.unsettled,
            positions,
            nav,
            value / nav if nav else ZERO,
            turnover,
            sum((x.fees.total for x in trades), ZERO),
            sum((x.slippage for x in trades), ZERO),
            rights_value,
        )
