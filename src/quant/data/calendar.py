"""Trading calendar derived from the data itself.

We do not hard-code exchange holidays. The sessions are the dates on which the
benchmark index (NIFTY 50) actually traded, which is authoritative and updates
automatically.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

import numpy as np
import pandas as pd

__all__ = ["TradingCalendar", "session_votes"]


def _as_timestamp(value: date | datetime | str | pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    return ts.normalize()


@dataclass(frozen=True)
class TradingCalendar:
    """Sorted, unique, timezone-naive session dates."""

    sessions: pd.DatetimeIndex

    def __post_init__(self) -> None:
        sessions = pd.DatetimeIndex(self.sessions)
        if sessions.tz is not None:
            sessions = sessions.tz_localize(None)
        sessions = sessions.normalize().astype("datetime64[ns]").unique().sort_values()
        object.__setattr__(self, "sessions", sessions)

    # ------------------------------------------------------------------ builders

    @classmethod
    def from_sessions(cls, dates) -> "TradingCalendar":
        return cls(pd.DatetimeIndex(dates))

    @classmethod
    def from_index_bars(
        cls, index_bars: pd.DataFrame, index: str = "NIFTY50"
    ) -> "TradingCalendar":
        """Build the calendar from one index's bar dates (default NIFTY 50)."""

        rows = index_bars.loc[index_bars["index"] == index, "date"]
        if rows.empty:
            raise ValueError(f"no rows for index '{index}' to build a calendar from")
        return cls(pd.DatetimeIndex(rows))

    @classmethod
    def from_sources(
        cls,
        dates_by_source: Mapping[str, Iterable],
        *,
        min_votes: int = 2,
    ) -> "TradingCalendar":
        """Sessions = dates present in at least ``min_votes`` independent sources.

        No single data series is complete. In Yahoo's NSE data the NIFTY 50
        index misses real sessions (e.g. 1 Jan 2019, Muhurat days) while some
        stock series carry a phantom bar on a real exchange holiday. Majority
        voting across independent sources (NIFTY 50 index, NIFTY 500 index and
        stock bars) drops one-source phantoms and keeps sessions two sources
        agree on.
        """

        if min_votes < 1:
            raise ValueError("min_votes must be >= 1")
        votes = session_votes(dates_by_source)
        sessions = votes.index[votes >= min_votes]
        return cls(pd.DatetimeIndex(sessions))

    # ------------------------------------------------------------------ basics

    def __len__(self) -> int:
        return len(self.sessions)

    def __contains__(self, value: object) -> bool:
        try:
            return self.is_session(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False

    @property
    def first(self) -> pd.Timestamp:
        return self.sessions[0]

    @property
    def last(self) -> pd.Timestamp:
        return self.sessions[-1]

    def is_session(self, day: date | datetime | str | pd.Timestamp) -> bool:
        ts = _as_timestamp(day)
        idx = int(np.searchsorted(self.sessions.values, ts.to_datetime64()))
        return idx < len(self.sessions) and self.sessions[idx] == ts

    # ------------------------------------------------------------------ navigation

    def _search(self, day, side: str) -> int:
        ts = _as_timestamp(day)
        return int(np.searchsorted(self.sessions.values, ts.to_datetime64(), side=side))

    def next_session(self, day: date | datetime | str | pd.Timestamp) -> pd.Timestamp:
        """First session strictly after ``day``. Raises if beyond the calendar."""

        idx = self._search(day, "right")
        if idx >= len(self.sessions):
            raise IndexError(f"no trading session after {day}")
        return self.sessions[idx]

    def prev_session(self, day: date | datetime | str | pd.Timestamp) -> pd.Timestamp:
        """Last session strictly before ``day``. Raises if before the calendar."""

        idx = self._search(day, "left") - 1
        if idx < 0:
            raise IndexError(f"no trading session before {day}")
        return self.sessions[idx]

    def on_or_before(self, day: date | datetime | str | pd.Timestamp) -> pd.Timestamp:
        """Last session on or before ``day``."""

        idx = self._search(day, "right") - 1
        if idx < 0:
            raise IndexError(f"no trading session on or before {day}")
        return self.sessions[idx]

    def on_or_after(self, day: date | datetime | str | pd.Timestamp) -> pd.Timestamp:
        """First session on or after ``day``."""

        idx = self._search(day, "left")
        if idx >= len(self.sessions):
            raise IndexError(f"no trading session on or after {day}")
        return self.sessions[idx]

    def between(
        self,
        start: date | datetime | str | pd.Timestamp | None = None,
        end: date | datetime | str | pd.Timestamp | None = None,
    ) -> pd.DatetimeIndex:
        """Sessions within ``[start, end]`` (inclusive on both ends)."""

        left = None if start is None else self._search(start, "left")
        right = None if end is None else self._search(end, "right")
        return self.sessions[left:right]

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame({"date": self.sessions})


def session_votes(dates_by_source: Mapping[str, Iterable]) -> pd.Series:
    """Number of sources containing each candidate date.

    Returns an integer Series indexed by normalized date, sorted ascending.
    Each source contributes at most one vote per date, even if it has duplicates.
    """

    counts: dict[pd.Timestamp, int] = {}
    for dates in dates_by_source.values():
        unique = {_as_timestamp(d) for d in dates}
        for day in unique:
            counts[day] = counts.get(day, 0) + 1
    if not counts:
        return pd.Series(dtype="int64", index=pd.DatetimeIndex([], name="date"))
    series = pd.Series(counts, dtype="int64").sort_index()
    series.index = pd.DatetimeIndex(series.index, name="date").astype("datetime64[ns]")
    return series
