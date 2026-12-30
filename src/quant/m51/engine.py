"""M5.1 execution supplement. Preserve the registered engine as a replay reference."""

from collections import defaultdict, deque
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import numpy as np

from quant.data.adjustments import OHLC, future_split_factor, historical_bars
from quant.data.portal import DataPortal
from quant.data.store import ParquetStore
from quant.engine.backtest import BarContext, Result, Strategy
from quant.engine.broker import (
    Broker as OriginalBroker,
)
from quant.engine.broker import (
    OpenPriceSlippage,
    Rejection,
    Settings,
    plan,
)
from quant.engine.costs import CostModel, money
from quant.engine.portfolio import Disposal, Split
from quant.engine.portfolio import Portfolio as OriginalPortfolio
from quant.engine.rights import RightsBook, RightsPlan


def ratio_of(value):
    # Recover recurring exchange ratios such as 4/3, never approximate an
    # unrelated factor. Fail closed on unsupported precision.
    raw = Fraction(value)
    ratio = raw.limit_denominator(1_000_000)
    if ratio <= 0 or abs(raw - ratio) > Fraction(1, 10**12):
        raise ValueError("Invalid share ratio")
    return ratio


def decimal(q):
    return Decimal(q.numerator) / q.denominator


class Portfolio(OriginalPortfolio):
    """Exact lot quantities with the original paise rounding on allocation."""

    def quantity(self, symbol):
        total = sum((Fraction(l.qty) for l in self.lots.get(symbol, ())), Fraction())
        if total.denominator != 1:
            raise ValueError("Non-integral aggregate inventory")
        return int(total)

    def split(self, symbol, ratio, *, floor_bonus=False):
        before = self.quantity(symbol)
        factor = ratio_of(ratio)
        award = before * factor
        if award.denominator != 1 and not (floor_bonus and factor > 1):
            raise ValueError("Fractional entitlement")
        # Maintain only the presentation scale of the original Decimal CSV.
        # Quantities used in all arithmetic are exact fractions.
        accumulated = allocated = Decimal("0.00")
        for lot in self.lots.get(symbol, ()):
            shown = getattr(lot, "display", lot.qty)
            if (ratio * before) % 1:
                accumulated += shown
                cumulative = accumulated * int(award) / before
                lot.display = cumulative - allocated
                allocated = cumulative
            else:
                lot.display = shown * ratio
            lot.qty = Fraction(lot.qty) * int(award) / before

    def _dispose(self, day, symbol, remaining, net, sale_stt):
        lots = self.lots[symbol]
        printed = remaining
        remaining = Fraction(remaining)
        while remaining:
            lot = lots[0]
            units = Fraction(lot.qty)
            take = min(remaining, units)

            shown = getattr(lot, "display", lot.qty)
            label = min(printed, shown)
            lot.display = shown - label
            printed -= label

            def allocate(amount, total, take=take):
                part = take / total
                return money(amount * part.numerator / part.denominator)

            basis = allocate(lot.basis, units)
            proceeds = allocate(net, remaining)
            entry = allocate(lot.stt, units)
            exit_fee = allocate(sale_stt, remaining)
            self.closed.append(
                Disposal(
                    symbol,
                    lot.opened,
                    day,
                    label if label == decimal(take) else decimal(take),
                    basis,
                    proceeds,
                    proceeds - basis,
                    entry + exit_fee,
                )
            )
            lot.qty = units - take
            lot.basis -= basis
            lot.stt -= entry
            sale_stt -= exit_fee
            net -= proceeds
            remaining -= take
            if not lot.qty:
                lots.popleft()
        if not lots:
            del self.lots[symbol]


class Broker(OriginalBroker):
    def _execute_one(self, day, order, opens, ratios, charged, reserve):
        if order.symbol in ratios:
            ratio = ratio_of(ratios[order.symbol])
            order = replace(
                order, qty=int(order.qty * ratio), adv=order.adv * float(ratio)
            )
        super()._execute_one(day, order, opens, {}, charged, reserve)


class NativePortal(DataPortal):
    """Recover exchange ticks once, then adjust signals using only visible events."""

    def __init__(self, store, as_of=None):
        super().__init__(store, as_of)
        raw = super().bars()
        # Exchange rows are in paise. Isolated synthetic or vendor stores
        # can carry finer prices, including mechanically computed OHLC.
        precision = (
            2 if "source" not in raw or raw.source.eq("nse_archive").all() else 10
        )
        for col, places in [(c, precision) for c in OHLC] + [("volume", 0)]:
            rounded = raw[col].round(places)
            if not np.allclose(raw[col], rounded, rtol=1e-13, atol=1e-8):
                raise ValueError(f"Non-native {col} precision")
            raw[col] = rounded
        self._panels = {}
        self._feed = None
        self._native = raw.drop(columns="adj_close")
        self._events = super().corporate_actions()
        cash = self._events.type == "dividend"
        self._events.loc[cash, "value"] = self._events.loc[cash, "value"].round(10)

    def close_panel(self, symbols=None, start=None, end=None, *, adjusted=True):
        if not isinstance(symbols, tuple):
            return super().close_panel(symbols, start, end, adjusted=adjusted)
        key = (self.as_of, symbols, start, end, adjusted)
        if key not in self._panels:
            self._panels[key] = super().close_panel(
                symbols, start, end, adjusted=adjusted
            )
        return self._panels[key].copy()

    def _execution(self):
        if self._feed is None:
            bars = self._native
            if bars.duplicated(["date", "symbol"]).any():
                raise ValueError("Duplicate execution bars")
            self._feed = {}
            for r in bars.itertuples():
                opens, prices, volumes = self._feed.setdefault(r.date, ({}, {}, {}))
                opens[r.symbol] = money(r.open)
                prices[r.symbol] = money(r.close)
                volumes[r.symbol] = r.volume
        if self.as_of is None:
            return self._feed
        return {d: data for d, data in self._feed.items() if d <= self.as_of}

    def with_as_of(self, as_of):
        from copy import copy

        view = copy(self)
        view._as_of = super().with_as_of(as_of).as_of
        return view

    def corporate_actions(self, symbols=None, since=None, until=None):
        start, end = self._window(since, until)
        frame = self._filter_dates(self._events, "ex_date", start, end)
        if symbols is not None:
            frame = frame[
                frame.symbol.isin([symbols] if isinstance(symbols, str) else symbols)
            ]
        return frame.copy()

    def bars(self, symbols=None, start=None, end=None, *, adjusted=False):
        start, end = self._window(start, end)
        frame = self._filter_dates(self._native, "date", None, end)
        if symbols is not None:
            frame = frame[
                frame.symbol.isin([symbols] if isinstance(symbols, str) else symbols)
            ]
        frame = frame.copy()
        if adjusted and not frame.empty:
            events = self.corporate_actions(symbols, until=end)
            factors = future_split_factor(frame, events)
            for col in OHLC:
                frame[col] /= factors
            frame["volume"] *= factors
            div = events.type == "dividend"
            events.loc[div, "value"] /= future_split_factor(
                events.loc[div].rename(columns={"ex_date": "date"}), events
            )
            frame = historical_bars(frame, events, adjusted=True)
        else:
            frame["adj_close"] = frame.close
        return self._filter_dates(frame, "date", start, None).reset_index(drop=True)


# Daily event sequence from the registered v1 engine. Only the portal, portfolio
# and broker bindings differ. No process-wide replacement of the reference engine.
def run_backtest(
    store: ParquetStore,
    strategy: Strategy,
    settings: Settings | None = None,
    *,
    rights: RightsPlan | None = None,
    start=None,
    end=None,
    costs=None,
    slippage=None,
) -> Result:
    settings = settings or Settings()
    portal = (
        store.with_as_of(end if end is not None else store.as_of)
        if isinstance(store, NativePortal)
        else NativePortal(store, end)
    )
    sessions = portal.calendar().between(start, end)
    if len(sessions) <= settings.warmup:
        raise ValueError("No sessions after warm-up")
    book = Portfolio(settings.capital)
    broker = Broker(
        book,
        settings,
        costs or CostModel.load(),
        slippage or OpenPriceSlippage(settings.spread_bps, settings.impact_bps),
    )
    claims = RightsBook(rights)
    result = Result(
        [], [], book.ledger, book.closed, broker.rejected, book, [], claims.rows
    )
    # Private execution feed. No adjusted close or end-of-day volume is passed to the broker.
    by_day = (
        store._execution() if isinstance(store, NativePortal) else portal._execution()
    )
    events = defaultdict(list)
    for a in portal.corporate_actions(since=sessions[0]).itertuples():
        events[a.ex_date].append(a)
    volumes = defaultdict(lambda: deque(maxlen=settings.adv_days))
    pending = []
    for i, day in enumerate(sessions):
        book.settle()
        first = len(book.ledger)
        claims.before_open(day, broker)
        ratios = {}
        for a in events[day]:
            if a.type == "split":
                ratio = Decimal(str(a.value))
                before = book.quantity(a.symbol)
                book.split(a.symbol, ratio, floor_bonus=settings.floor_bonus)
                if before or any(o.symbol == a.symbol for o in pending):
                    result.splits.append(
                        Split(day, a.symbol, ratio, before, book.quantity(a.symbol))
                    )
                ratios[a.symbol] = ratio
                volumes[a.symbol] = deque(
                    (v * float(ratio) for v in volumes[a.symbol]),
                    maxlen=settings.adv_days,
                )
        for a in events[day]:
            if a.type == "dividend":
                book.dividend(day, a.symbol, Decimal(str(a.value)))
        opens, prices, volume = by_day.get(day, ({}, {}, {}))
        broker.execute(day, pending, opens, ratios)
        pending = []

        missing = book.lots.keys() - prices.keys()
        if missing or any(not p.is_finite() or p <= 0 for p in prices.values()):
            raise ValueError(
                f"Missing or invalid closing mark on {day.date()}: {sorted(missing)}"
            )
        for symbol in volumes.keys() - prices.keys():
            volumes[symbol].append(0)
        for symbol, qty in volume.items():
            volumes[symbol].append(qty)
        rights_value = claims.mark(day, prices)
        if i < settings.warmup:
            continue
        snapshot = book.mark(day, prices, first, rights_value)
        result.daily.append(snapshot)
        ctx = BarContext(
            day,
            portal._store.universe_on(day, prices),
            portal.with_as_of(day),
            (i - settings.warmup) % settings.rebalance_every == 0,
            frozenset(snapshot.positions),
        )
        targets = strategy.on_bar(ctx)
        if targets is not None:
            if not set(targets) <= set(ctx.universe):
                raise ValueError("Target outside current universe")
            adv = {
                s: sum(v) / len(v)
                for s, v in volumes.items()
                if len(v) == settings.adv_days
            }
            pending = plan(snapshot, targets, prices, adv, settings)
            result.orders.extend(pending)
            if i == len(sessions) - 1:
                broker.rejected.extend(
                    Rejection(day, o.symbol, o.side, o.qty, "end_of_data")
                    for o in pending
                )
    return result
