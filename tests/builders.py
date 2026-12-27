"""Synthetic store builders shared by the offline tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.store import ParquetStore

# 30 consecutive business days: 2024-01-01 .. 2024-02-09
SESSIONS = pd.bdate_range("2024-01-01", periods=30)
SYMBOLS = ("AAA", "BBB")


def make_bars(
    symbol: str,
    sessions=SESSIONS,
    *,
    start: float = 100.0,
    daily_return: float = 0.002,
    volume_base: float = 1000.0,
) -> pd.DataFrame:
    """Well-formed bars with valid OHLC relationships and small daily moves."""

    dates = pd.DatetimeIndex(sessions)
    steps = np.concatenate(([1.0], np.full(len(dates) - 1, 1.0 + daily_return)))
    close = start * np.cumprod(steps)
    return pd.DataFrame(
        {
            "symbol": symbol,
            "date": dates,
            "open": close * 0.998,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "adj_close": close.copy(),
            "volume": volume_base + np.arange(len(dates), dtype="float64"),
            "source": "test",
        }
    )


def make_index_bars(
    name: str, sessions=SESSIONS, *, start: float = 20000.0
) -> pd.DataFrame:
    dates = pd.DatetimeIndex(sessions)
    steps = np.concatenate(([1.0], np.full(len(dates) - 1, 1.001)))
    close = start * np.cumprod(steps)
    return pd.DataFrame(
        {
            "index": name,
            "date": dates,
            "open": close * 0.998,
            "high": close * 1.005,
            "low": close * 0.995,
            "close": close,
            "volume": 500.0,
            "source": "test",
        }
    )


def make_bhavcopy_from_bars(
    bars: pd.DataFrame, *, tail_sessions: int = 5
) -> pd.DataFrame:
    """Matching official-style bhavcopy rows for the last ``tail_sessions`` sessions."""

    parts = []
    for symbol, grp in bars.groupby("symbol", sort=True):
        grp = grp.sort_values("date").copy()
        grp["prev_close"] = grp["close"].shift(1)
        tail = grp.tail(tail_sessions)
        parts.append(
            pd.DataFrame(
                {
                    "symbol": symbol,
                    "date": tail["date"].to_numpy(),
                    "series": "EQ",
                    "prev_close": tail["prev_close"].to_numpy(),
                    "open": tail["open"].to_numpy(),
                    "high": tail["high"].to_numpy(),
                    "low": tail["low"].to_numpy(),
                    "close": tail["close"].to_numpy(),
                    "last_price": tail["close"].to_numpy(),
                    "avg_price": tail["close"].to_numpy(),
                    "volume": tail["volume"].to_numpy(),
                    "turnover_lacs": 1.0,
                    "trades": 10.0,
                    "delivery_qty": tail["volume"].to_numpy() / 2.0,
                    "delivery_pct": 50.0,
                    "source": "test",
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def build_clean_store(root: str | Path) -> ParquetStore:
    """A small, fully consistent six-table store that passes every quality check."""

    store = ParquetStore(root)
    sessions = SESSIONS
    bars = pd.concat(
        [
            make_bars("AAA", sessions, start=100.0, daily_return=0.002),
            make_bars("BBB", sessions, start=250.0, daily_return=-0.001),
        ],
        ignore_index=True,
    )
    store.write("bars", bars)
    store.write(
        "index_bars",
        pd.concat(
            [
                make_index_bars("NIFTY50", sessions, start=20000.0),
                make_index_bars("NIFTY500", sessions, start=18000.0),
            ],
            ignore_index=True,
        ),
    )
    store.write("calendar", pd.DataFrame({"date": sessions}))
    store.write(
        "corporate_actions",
        pd.DataFrame(columns=["symbol", "ex_date", "type", "value", "source"]),
    )
    store.write(
        "instruments",
        pd.DataFrame(
            {
                "symbol": ["AAA", "BBB"],
                "name": ["Alpha Ltd", "Beta Ltd"],
                "industry": ["Test", "Test"],
                "series": ["EQ", "EQ"],
                "isin": ["INE000A01001", "INE000B01002"],
                "source": "test",
            }
        ),
    )
    store.write("bhavcopy_bars", make_bhavcopy_from_bars(bars, tail_sessions=5))
    return store


def build_dividend_store(root: str | Path) -> tuple[ParquetStore, pd.Timestamp, float]:
    """Clean store where AAA pays a dividend on SESSIONS[10] and adj_close reflects it."""

    store = build_clean_store(root)
    ex_date = pd.Timestamp(SESSIONS[10])
    dividend = 2.0
    bars = store.read("bars").copy()
    aaa = bars["symbol"] == "AAA"
    aaa_sorted = bars.loc[aaa].sort_values("date")
    prev_close = float(
        aaa_sorted.loc[aaa_sorted["date"] == pd.Timestamp(SESSIONS[9]), "close"].iloc[0]
    )
    factor_before = 1.0 - dividend / prev_close
    before = aaa & (bars["date"] < ex_date)
    bars.loc[before, "adj_close"] = bars.loc[before, "close"] * factor_before
    store.write("bars", bars)
    store.write(
        "corporate_actions",
        pd.DataFrame(
            {
                "symbol": ["AAA"],
                "ex_date": [ex_date],
                "type": ["dividend"],
                "value": [dividend],
                "source": ["test"],
            }
        ),
    )
    return store, ex_date, dividend
