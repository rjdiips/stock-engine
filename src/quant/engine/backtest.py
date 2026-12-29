"""Daily close decisions, next-session open fills, T+1 sale proceeds."""

from collections import defaultdict, deque
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

import pandas as pd

from quant.data.portal import DataPortal
from quant.data.store import ParquetStore

from .broker import Broker, OpenPriceSlippage, Order, Rejection, Settings, plan
from .costs import CostModel, money
from .portfolio import Daily, Disposal, Entry, Portfolio, Split
from .rights import Claim, RightsBook, RightsPlan


@dataclass(frozen=True)
class BarContext:
    bar_date: pd.Timestamp
    universe: tuple[str, ...]
    _portal: DataPortal
    _rebalance: bool
    held: frozenset[str] = frozenset()

    def is_rebalance_bar(self):
        return self._rebalance

    def closes(self, n: int) -> pd.DataFrame:
        """Aligned, point-in-time total-return prices only for today's members."""
        if type(n) is not int or n <= 0:
            raise ValueError("Expected a positive lookback")
        sessions = self._portal.calendar().sessions[-n:]
        return self._portal.close_panel(self.universe, start=sessions[0]).reindex(
            index=sessions, columns=self.universe
        )

    def history(self, symbol: str, field: str, n: int) -> pd.Series:
        if (
            type(n) is not int
            or n <= 0
            or field not in {"open", "high", "low", "close", "volume", "adj_close"}
        ):
            raise ValueError("Expected a price or volume field and a positive length")
        if symbol not in self.universe:
            raise ValueError("Symbol outside current universe")
        bars = self._portal.bars(symbol, adjusted=True)
        return bars.set_index("date")[field].tail(n).copy()


class Strategy(Protocol):
    def on_bar(self, ctx: BarContext) -> dict[str, float] | None:
        """None holds positions. A mapping replaces all targets."""
        ...


@dataclass
class Result:
    daily: list[Daily]
    orders: list[Order]
    ledger: list[Entry]
    closed: list[Disposal]
    rejected: list[Rejection]
    portfolio: Portfolio
    splits: list[Split]
    rights: list[Claim]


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
    portal = DataPortal(store, end)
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
    bars = portal.bars(start=sessions[0])
    if bars.duplicated(["date", "symbol"]).any():
        raise ValueError("Duplicate execution bars")
    by_day = {d: g for d, g in bars.groupby("date")}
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
        frame = by_day.get(day, bars.iloc[:0])
        opens = {r.symbol: money(r.open) for r in frame.itertuples()}
        broker.execute(day, pending, opens, ratios)
        pending = []
        prices = {r.symbol: money(r.close) for r in frame.itertuples()}
        missing = book.lots.keys() - prices.keys()
        if missing or any(not p.is_finite() or p <= 0 for p in prices.values()):
            raise ValueError(
                f"Missing or invalid closing mark on {day.date()}: {sorted(missing)}"
            )
        for symbol in volumes.keys() - prices.keys():
            volumes[symbol].append(0)
        for r in frame.itertuples():
            volumes[r.symbol].append(r.volume)
        rights_value = claims.mark(day, prices)
        if i < settings.warmup:
            continue
        snapshot = book.mark(day, prices, first, rights_value)
        result.daily.append(snapshot)
        ctx = BarContext(
            day,
            store.universe_on(day, prices),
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
