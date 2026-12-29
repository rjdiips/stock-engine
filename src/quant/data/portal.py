"""Point-in-time access to the data store.

Strategies and the backtest engine never touch the store directly. They read
through a ``DataPortal`` whose ``as_of`` date caps everything it returns: no
bar, corporate action or bhavcopy row dated after ``as_of`` can ever leak out.
That makes look-ahead bias a structural bug rather than a matter of discipline.

Example
-------
>>> portal = DataPortal(store, as_of="2020-03-31")
>>> portal.bars(["RELIANCE", "INFY"], adjusted=True)   # only data <= 2020-03-31
>>> portal.close_panel(adjusted=True)                   # wide date x symbol matrix
>>> portal.with_as_of("2020-03-30")                     # narrower view
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime

import pandas as pd

from quant.data.adjustments import future_split_factor, historical_bars
from quant.data.calendar import TradingCalendar
from quant.data.store import ParquetStore

__all__ = ["DataPortal"]

DateLike = date | datetime | str | pd.Timestamp


def _normalize_day(value: DateLike) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if pd.isna(ts):
        raise ValueError("A valid session date is required")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Kolkata").tz_localize(None)
    return ts.normalize()


def _as_list(values: str | Iterable[str] | None) -> list[str] | None:
    if values is None:
        return None
    if isinstance(values, str):
        return [values]
    return list(values)


class DataPortal:
    """Point-in-time view of a ``ParquetStore``.

    Parameters
    ----------
    store:
        The backing store.
    as_of:
        Inclusive cutoff date. ``None`` means "everything in the store" and is
        intended for reporting and quality checks, not for strategy research.
    """

    def __init__(self, store: ParquetStore, as_of: DateLike | None = None):
        self._store = store
        self._as_of = None if as_of is None else _normalize_day(as_of)

    @property
    def as_of(self) -> pd.Timestamp | None:
        return self._as_of

    def with_as_of(self, as_of: DateLike) -> DataPortal:
        """A new portal viewing the same store at a different date."""

        cutoff = _normalize_day(as_of)
        if self._as_of is not None and cutoff > self._as_of:
            raise ValueError("Only the engine can advance the cutoff")
        return DataPortal(self._store, cutoff)

    # ------------------------------------------------------------------ helpers

    def _window(
        self, start: DateLike | None, end: DateLike | None
    ) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
        """Clamp the requested window to ``as_of``."""

        end_ts = None if end is None else _normalize_day(end)
        if self._as_of is not None and (end_ts is None or end_ts > self._as_of):
            end_ts = self._as_of
        start_ts = None if start is None else _normalize_day(start)
        return start_ts, end_ts

    @staticmethod
    def _filter_dates(
        frame: pd.DataFrame,
        column: str,
        start: pd.Timestamp | None,
        end: pd.Timestamp | None,
    ) -> pd.DataFrame:
        if start is not None and end is not None and start > end:
            return frame.iloc[0:0]
        mask = pd.Series(True, index=frame.index)
        if start is not None:
            mask &= frame[column] >= start
        if end is not None:
            mask &= frame[column] <= end
        return frame.loc[mask]

    # ------------------------------------------------------------------ bars

    def bars(
        self,
        symbols: str | Sequence[str] | None = None,
        start: DateLike | None = None,
        end: DateLike | None = None,
        *,
        adjusted: bool = False,
    ) -> pd.DataFrame:
        """Long-format stock bars with dates in ``[start, end] ∩ (-inf, as_of]``.

        ``adjusted=False`` (default) returns the reconstructed as-traded OHLC
        for fills and accounting. ``adjusted=True`` returns total-return prices
        for signals and returns.
        """

        frame = self._store.read("bars")
        wanted = _as_list(symbols)
        if wanted is not None:
            frame = frame.loc[frame["symbol"].isin(wanted)]
        start_ts, end_ts = self._window(start, end)
        frame = self._filter_dates(frame, "date", None, end_ts)
        frame = historical_bars(
            frame, self._store.read("corporate_actions"), adjusted=adjusted
        )
        return self._filter_dates(frame, "date", start_ts, None).reset_index(drop=True)

    def close_panel(
        self,
        symbols: str | Sequence[str] | None = None,
        start: DateLike | None = None,
        end: DateLike | None = None,
        *,
        adjusted: bool = True,
    ) -> pd.DataFrame:
        """Wide ``date x symbol`` matrix of closes (total-return adjusted by default)."""

        frame = self.bars(symbols, start, end, adjusted=adjusted)
        if frame.empty:
            columns = _as_list(symbols) or []
            return pd.DataFrame(
                index=pd.DatetimeIndex([], name="date", dtype="datetime64[ns]"),
                columns=columns,
                dtype="float64",
            )
        panel = frame.pivot(index="date", columns="symbol", values="close")
        panel = panel.sort_index().sort_index(axis=1)
        panel.columns.name = None
        return panel

    # ------------------------------------------------------------------ indices

    def index_bars(
        self,
        indices: str | Sequence[str] | None = None,
        start: DateLike | None = None,
        end: DateLike | None = None,
    ) -> pd.DataFrame:
        frame = self._store.read("index_bars")
        wanted = _as_list(indices)
        if wanted is not None:
            frame = frame.loc[frame["index"].isin(wanted)]
        start_ts, end_ts = self._window(start, end)
        frame = self._filter_dates(frame, "date", start_ts, end_ts)
        return frame.reset_index(drop=True)

    def index_close_panel(
        self,
        indices: str | Sequence[str] | None = None,
        start: DateLike | None = None,
        end: DateLike | None = None,
    ) -> pd.DataFrame:
        frame = self.index_bars(indices, start, end)
        if frame.empty:
            columns = _as_list(indices) or []
            return pd.DataFrame(
                index=pd.DatetimeIndex([], name="date", dtype="datetime64[ns]"),
                columns=columns,
                dtype="float64",
            )
        panel = frame.pivot(index="date", columns="index", values="close")
        panel = panel.sort_index().sort_index(axis=1)
        panel.columns.name = None
        return panel

    # ------------------------------------------------------------------ other tables

    def corporate_actions(
        self,
        symbols: str | Sequence[str] | None = None,
        since: DateLike | None = None,
        until: DateLike | None = None,
    ) -> pd.DataFrame:
        frame = self._store.read("corporate_actions")
        wanted = _as_list(symbols)
        if wanted is not None:
            frame = frame.loc[frame["symbol"].isin(wanted)]
        since_ts = None if since is None else _normalize_day(since)
        until_ts = None if until is None else _normalize_day(until)
        start_ts, end_ts = self._window(since_ts, until_ts)
        frame = self._filter_dates(frame, "ex_date", start_ts, end_ts).reset_index(
            drop=True
        )
        div = frame["type"] == "dividend"
        if div.any():
            dates = frame.loc[div].rename(columns={"ex_date": "date"})
            frame.loc[div, "value"] *= future_split_factor(
                dates, self._store.read("corporate_actions")
            )
        return frame

    def bhavcopy_bars(
        self,
        symbols: str | Sequence[str] | None = None,
        start: DateLike | None = None,
        end: DateLike | None = None,
        *,
        series: str | Sequence[str] | None = None,
    ) -> pd.DataFrame:
        frame = self._store.read("bhavcopy_bars")
        wanted = _as_list(symbols)
        if wanted is not None:
            frame = frame.loc[frame["symbol"].isin(wanted)]
        wanted_series = _as_list(series)
        if wanted_series is not None:
            frame = frame.loc[frame["series"].isin(wanted_series)]
        start_ts, end_ts = self._window(start, end)
        frame = self._filter_dates(frame, "date", start_ts, end_ts)
        return frame.reset_index(drop=True)

    def instruments(self) -> pd.DataFrame:
        """Static reference table (names, ISINs, industries)."""

        if self._as_of is not None:
            raise PermissionError(
                "Snapshot metadata is unavailable to historical strategies"
            )
        return self._store.read("instruments").copy()

    # ------------------------------------------------------------------ calendar & summary

    def calendar(self) -> TradingCalendar:
        """Observed sessions through the cutoff."""
        dates = self._store.read("calendar")["date"]
        if self._as_of is not None:
            dates = dates[dates <= self._as_of]
        return TradingCalendar.from_sessions(dates)

    def universe(self) -> tuple[str, ...]:
        """Investable symbols on the latest visible session, including PIT warm-up."""
        calendar = self.calendar()
        if not len(calendar):
            return ()
        day = calendar.last
        bars = self._store.read("bars")
        symbols = bars.loc[bars.date.eq(day), "symbol"]
        return self._store.universe_on(day, dict.fromkeys(symbols))

    def latest_bar_date(self) -> pd.Timestamp | None:
        """Most recent stock bar date visible through this portal."""

        frame = self._store.read("bars")
        if self._as_of is not None:
            frame = frame.loc[frame["date"] <= self._as_of]
        if frame.empty:
            return None
        return pd.Timestamp(frame["date"].max())

    def summary(self) -> dict[str, object]:
        """Small dictionary describing the stored data (for CLI output/tests)."""

        result: dict[str, object] = {
            "as_of": None if self._as_of is None else str(self._as_of.date())
        }
        if self._store.exists("bars"):
            bars = self._filter_dates(
                self._store.read("bars"), "date", None, self._as_of
            )
            result.update(
                {
                    "n_bars": len(bars),
                    "n_symbols": int(bars["symbol"].nunique()) if not bars.empty else 0,
                    "first_bar_date": None
                    if bars.empty
                    else str(bars["date"].min().date()),
                    "last_bar_date": None
                    if bars.empty
                    else str(bars["date"].max().date()),
                }
            )
        else:
            result.update(
                {
                    "n_bars": 0,
                    "n_symbols": 0,
                    "first_bar_date": None,
                    "last_bar_date": None,
                }
            )
        if self._store.exists("index_bars"):
            idx = self.index_bars()
            result["indices"] = (
                sorted(idx["index"].unique().tolist()) if not idx.empty else []
            )
        else:
            result["indices"] = []
        if self._store.exists("bhavcopy_bars"):
            bhav = self.bhavcopy_bars()
            result["bhavcopy_sessions"] = (
                int(bhav["date"].nunique()) if not bhav.empty else 0
            )
        else:
            result["bhavcopy_sessions"] = 0
        if self._store.exists("corporate_actions"):
            actions = self.corporate_actions()
            result["n_actions"] = len(actions)
        else:
            result["n_actions"] = 0
        return result
