"""Yahoo Finance daily-bar fetcher for NSE symbols and indices.

We call ``yf.download(..., auto_adjust=False, actions=True)`` and keep both:

- ``Close`` / ``Open`` / ``High`` / ``Low``: split-adjusted, NOT dividend
  adjusted (our "raw" trading prices).
- ``Adj Close``: adjusted for splits AND dividends (total-return series).
- ``Dividends`` and ``Stock Splits``: corporate-action history.

Yahoo Finance is an unofficial, best-effort source: it can rate-limit, miss
bars, or have bad adjustments. That is why every sync is cross-checked against
official NSE bhavcopy data and run through ``quant.data.quality``.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

__all__ = [
    "IST",
    "YahooFetchResult",
    "fetch_daily",
    "latest_complete_session_cutoff",
    "parse_download_frame",
]

IST = ZoneInfo("Asia/Kolkata")
# NSE closes at 15:30 IST; wait until 16:00 before trusting the same day's bar.
FINAL_AFTER = dtime(16, 0)
NSE_SUFFIX = ".NS"
BAR_FIELDS = ("Open", "High", "Low", "Close", "Adj Close", "Volume")
ACTION_FIELDS = ("Dividends", "Stock Splits")


@dataclass
class YahooFetchResult:
    bars: pd.DataFrame
    index_bars: pd.DataFrame
    actions: pd.DataFrame
    failed: list[str] = field(default_factory=list)


def latest_complete_session_cutoff(now_ist: datetime | None = None) -> date:
    """Latest calendar date whose daily bar can be treated as final.

    Before 16:00 IST we assume today's bar is still forming or not yet settled,
    so the cutoff is yesterday. Weekends/holidays simply have no bars, so the
    returned date is only an upper bound (the actual last session is data-driven).
    """

    now = now_ist or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    else:
        now = now.astimezone(IST)
    today = now.date()
    return today if now.time() >= FINAL_AFTER else today - timedelta(days=1)


def _normalize_dates(index: pd.Index) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    return idx.normalize().astype("datetime64[ns]")


def parse_download_frame(
    frame: pd.DataFrame, ticker: str, *, end: date | None = None
) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """Split one ticker's slice of a ``yf.download`` frame into bars and actions.

    Returns ``(bars, actions)`` or ``None`` if there is no usable data.
    Works for both MultiIndex columns ``(ticker, field)`` and flat field columns.
    The caller decides how to name rows (stock symbol vs index name).
    """

    if frame is None or frame.empty:
        return None

    if isinstance(frame.columns, pd.MultiIndex):
        level0 = frame.columns.get_level_values(0)
        if ticker not in level0:
            return None
        sub = frame[ticker].copy()
    else:
        sub = frame.copy()

    if any(field not in sub.columns for field in BAR_FIELDS):
        return None

    sub = sub.sort_index()
    dates = _normalize_dates(sub.index)
    sub = sub.set_axis(dates, axis=0)
    sub = sub[~sub.index.duplicated(keep="last")]

    if end is not None:
        sub = sub.loc[sub.index <= pd.Timestamp(end)]

    bars = pd.DataFrame(
        {
            "date": sub.index,
            "open": pd.to_numeric(sub["Open"], errors="coerce").to_numpy(
                dtype="float64"
            ),
            "high": pd.to_numeric(sub["High"], errors="coerce").to_numpy(
                dtype="float64"
            ),
            "low": pd.to_numeric(sub["Low"], errors="coerce").to_numpy(dtype="float64"),
            "close": pd.to_numeric(sub["Close"], errors="coerce").to_numpy(
                dtype="float64"
            ),
            "adj_close": pd.to_numeric(sub["Adj Close"], errors="coerce").to_numpy(
                dtype="float64"
            ),
            "volume": pd.to_numeric(sub["Volume"], errors="coerce")
            .fillna(0.0)
            .to_numpy(dtype="float64"),
        }
    )
    bars = bars.dropna(subset=["open", "high", "low", "close", "adj_close"])
    bars = bars.loc[bars["close"] > 0].reset_index(drop=True)

    action_frames: list[pd.DataFrame] = []
    for field_name, action_type in (
        ("Dividends", "dividend"),
        ("Stock Splits", "split"),
    ):
        if field_name not in sub.columns:
            continue
        values = pd.to_numeric(sub[field_name], errors="coerce")
        hits = values[(values > 0) & values.notna()]
        if hits.empty:
            continue
        action_frames.append(
            pd.DataFrame(
                {
                    "ex_date": hits.index,
                    "type": action_type,
                    "value": hits.to_numpy(dtype="float64"),
                }
            )
        )
    if action_frames:
        actions = pd.concat(action_frames, ignore_index=True)
        actions = actions.sort_values(["ex_date", "type"]).reset_index(drop=True)
    else:
        actions = pd.DataFrame(columns=["ex_date", "type", "value"])

    if bars.empty:
        return None
    return bars, actions


def _download_chunk(
    tickers: list[str],
    start: date,
    end_exclusive: date,
    *,
    retries: int,
    retry_wait: float,
) -> pd.DataFrame | None:
    """Download one chunk with retries. Returns ``None`` if every attempt fails."""

    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            frame = yf.download(
                tickers=tickers,
                start=start.isoformat(),
                end=end_exclusive.isoformat(),
                auto_adjust=False,
                actions=True,
                group_by="ticker",
                threads=True,
                progress=False,
                ignore_tz=True,
            )
            if frame is not None and not frame.empty:
                return frame
        except Exception as exc:  # noqa: BLE001 - yfinance raises many different types
            last_error = exc
        if attempt < retries:
            time.sleep(retry_wait * (attempt + 1))
    if last_error is not None:
        print(
            f"[yfinance] chunk failed after retries: {type(last_error).__name__}: {last_error}"
        )
    return None


def fetch_daily(
    stocks: Sequence[str],
    indices: Mapping[str, str],
    start: date,
    end: date,
    *,
    chunk_size: int = 20,
    retries: int = 2,
    retry_wait: float = 2.0,
) -> YahooFetchResult:
    """Fetch daily bars for NSE ``stocks`` and ``indices`` over ``[start, end]``.

    ``stocks`` are plain NSE symbols (``RELIANCE``); the Yahoo suffix (``.NS``)
    is added here. ``indices`` maps our index name to a Yahoo ticker, e.g.
    ``{"NIFTY50": "^NSEI"}``.
    """

    end_exclusive = end + timedelta(days=1)
    bars_parts: list[pd.DataFrame] = []
    actions_parts: list[pd.DataFrame] = []
    index_parts: list[pd.DataFrame] = []
    failed: list[str] = []

    # ---- stocks -----------------------------------------------------------
    stock_list = list(dict.fromkeys(stocks))
    ticker_to_symbol = {f"{symbol}{NSE_SUFFIX}": symbol for symbol in stock_list}
    tickers = list(ticker_to_symbol)
    for offset in range(0, len(tickers), chunk_size):
        chunk = tickers[offset : offset + chunk_size]
        frame = _download_chunk(
            chunk, start, end_exclusive, retries=retries, retry_wait=retry_wait
        )
        for ticker in chunk:
            symbol = ticker_to_symbol[ticker]
            parsed = (
                parse_download_frame(frame, ticker, end=end)
                if frame is not None
                else None
            )
            if parsed is None:
                # Retry the single ticker on its own; one bad symbol should not
                # sink the whole chunk.
                single = _download_chunk(
                    [ticker],
                    start,
                    end_exclusive,
                    retries=retries,
                    retry_wait=retry_wait,
                )
                parsed = (
                    parse_download_frame(single, ticker, end=end)
                    if single is not None
                    else None
                )
            if parsed is None:
                failed.append(symbol)
                continue
            stock_frame, action_frame = parsed
            stock_frame.insert(0, "symbol", symbol)
            stock_frame["source"] = "yfinance"
            bars_parts.append(stock_frame)
            if not action_frame.empty:
                action_frame.insert(0, "symbol", symbol)
                action_frame["source"] = "yfinance"
                actions_parts.append(action_frame)

    # ---- indices ----------------------------------------------------------
    for name, ticker in indices.items():
        frame = _download_chunk(
            [ticker], start, end_exclusive, retries=retries, retry_wait=retry_wait
        )
        parsed = (
            parse_download_frame(frame, ticker, end=end) if frame is not None else None
        )
        if parsed is None:
            failed.append(ticker)
            continue
        idx_frame, _ = parsed
        idx_frame = idx_frame.loc[:, ["date", "open", "high", "low", "close", "volume"]]
        idx_frame.insert(0, "index", name)
        idx_frame["source"] = "yfinance"
        index_parts.append(idx_frame)

    empty_bars = pd.DataFrame(
        columns=[
            "symbol",
            "date",
            "open",
            "high",
            "low",
            "close",
            "adj_close",
            "volume",
            "source",
        ]
    )
    empty_index = pd.DataFrame(
        columns=["index", "date", "open", "high", "low", "close", "volume", "source"]
    )
    empty_actions = pd.DataFrame(
        columns=["symbol", "ex_date", "type", "value", "source"]
    )

    bars = pd.concat(bars_parts, ignore_index=True) if bars_parts else empty_bars
    index_bars = (
        pd.concat(index_parts, ignore_index=True) if index_parts else empty_index
    )
    actions = (
        pd.concat(actions_parts, ignore_index=True) if actions_parts else empty_actions
    )

    if not bars.empty:
        bars = bars.sort_values(["symbol", "date"]).reset_index(drop=True)
    if not index_bars.empty:
        index_bars = index_bars.sort_values(["index", "date"]).reset_index(drop=True)
    if not actions.empty:
        actions = actions.sort_values(["symbol", "ex_date", "type"]).reset_index(
            drop=True
        )

    return YahooFetchResult(
        bars=bars, index_bars=index_bars, actions=actions, failed=failed
    )
