"""Synthetic reproductions at 680bba3. Assertions describe observed defects."""

from decimal import Decimal as D
from types import SimpleNamespace

import numpy as np
import pandas as pd

from quant.data.pit import actions_for, normalise_bars
from quant.data.portal import DataPortal
from quant.engine.backtest import BarContext, run_backtest
from quant.engine.broker import Broker, OpenPriceSlippage, Order, Settings
from quant.engine.costs import ZERO, Charges, CostModel
from quant.engine.portfolio import Entry, Portfolio
from quant.metrics.significance import paired_blocks
from quant.stage4.audit import REHEARSAL, check_calendar, reconcile
from quant.strategies import Signal

dates = pd.bdate_range("2018-01-01", periods=128)
day = dates[0]


def store(symbols, prices, ratio):
    days = dates[: len(prices)]
    bars = pd.concat(
        [
            pd.DataFrame(
                {
                    "date": days,
                    "symbol": s,
                    "volume": 1000000,
                    "open": prices,
                    "high": prices,
                    "low": prices,
                    "close": prices,
                }
            )
            for s in symbols
        ]
    )
    actions = pd.DataFrame(
        [
            {
                "symbol": symbols[-1],
                "ex_date": days[-1],
                "type": "split",
                "value": ratio,
                "source": "test",
            }
        ]
    )
    b, a = normalise_bars(bars, actions)
    tables = {
        "calendar": pd.DataFrame({"date": days}),
        "bars": b,
        "corporate_actions": a,
    }
    return SimpleNamespace(
        read=tables.__getitem__, universe_on=lambda *args: tuple(symbols)
    )


def fill(ratio):
    data = store(["AAA"], np.full(22, 10.0), ratio)
    rule = SimpleNamespace(
        on_bar=lambda ctx: {"AAA": 1} if ctx.bar_date == dates[19] else None
    )
    result = run_backtest(data, rule, Settings(warmup=19), end=dates[20])
    return result.ledger[0].qty


def selections(ratio):
    symbols = tuple("ABCDEFGHIJK")
    prices = np.round(108 + np.random.default_rng(4).integers(0, 1000, 128) * 0.05, 2)
    ctx = BarContext(
        dates[126], symbols, DataPortal(store(symbols, prices, ratio), dates[126]), True
    )
    return set(Signal("retain_positions").on_bar(ctx))


def portfolio(quantities, ratio):
    p = Portfolio(500000)
    for q in quantities:
        p.trade(day, "X", "buy", q, D(100), Charges(), ZERO)
    p.split("X", ratio, floor_bonus=True)
    return p


def events(subject, n):
    ids = ["INE123456789", "INE123499999"]
    b = pd.DataFrame({"date": [day] * n, "isin": ids[:n], "symbol": list("XY")[:n]})
    r = pd.DataFrame(
        [{"exDate": "01-Jan-2018", "symbol": "X", "isin": ids[0], "subject": subject}]
    )
    a, e = actions_for(b, r)
    return list(a.value), len(e)


def main():
    assert (fill(1.0), fill(1 + 1 / 7)) == (10000, 9999)
    assert selections(1.0) ^ selections(1 + 1 / 3) == {"K", "J"}
    assert events("Capital reduction", 1) == ([], 0)
    assert events("Right Issue 1:4", 1) == ([], 0)
    assert events("Dividend Rs 2 per share + special dividend Rs 3/-", 1) == ([2.0], 0)
    assert events("Dividend Rs 2 per share", 2) == ([2.0, 2.0], 0)
    p = portfolio([42, 34, 53], D("1.5"))
    assert p.quantity("X") == 193
    p.trade(day, "X", "sell", 167, D(100), Charges(), ZERO)
    assert p.quantity("X") == 25
    ratio = D(str(1 + 1 / 3))
    p = portfolio([3], ratio)
    assert p.quantity("X") == 4
    broker = Broker(
        p, Settings(floor_bonus=True), CostModel.load(), OpenPriceSlippage(5, 20)
    )
    broker.execute(
        dates[1], [Order(day, "X", "sell", 3, 100000)], {"X": D(75)}, {"X": ratio}
    )
    assert p.quantity("X") == 1 and not broker.rejected
    bogus = Entry(day, "X", "buy", 1, D(100), D(100), Charges(), ZERO, ZERO)
    daily = SimpleNamespace(
        date=day,
        cash=D(500000),
        positions={"X": 1},
        unsettled=ZERO,
        rights_value=ZERO,
        nav=D(500100),
    )
    reconcile(
        SimpleNamespace(daily=[daily], ledger=[bogus], rights=[], splits=[]),
        Settings(),
        {day: {"X": D(100)}},
        {},
    )
    check_calendar(
        pd.to_datetime(
            [
                "2015-01-01",
                "2016-12-30",
                "2017-01-02",
                "2018-01-01",
                "2019-01-01",
                "2020-01-01",
                "2021-12-31",
            ]
        ),
        REHEARSAL,
    )
    x = pd.Series(np.random.default_rng(1).normal(0, 0.01, len(dates)), index=dates)
    assert paired_blocks(x, x.shift(1, freq="D"), 1, draws=100)["gap_ci"] == [0.0, 0.0]
    print("Synthetic failure cases reproduced")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    main()
