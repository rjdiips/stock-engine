"""NSE bhavcopy loader and sync.

The NSE publishes a full end-of-day file per trading session at

    https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv

with raw OHLC, previous close, traded quantity, turnover, trade count and
delivery quantity/percentage for every listed scrip (EQ, BE and other series).
It is the official source of truth and our cross-check against Yahoo data.

Caveats:
- Only one date per request; archives from 2020 onwards use this URL pattern.
  Older sessions use a different legacy format that is not handled yet.
- NSE can be slow or briefly return 403/404; the sync records missing dates
  instead of failing the whole run, and sleeps between requests.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from quant.data.calendar import TradingCalendar
from quant.data.schema import TABLES, empty_table
from quant.data.store import ParquetStore

__all__ = [
    "BHAVCOPY_URL",
    "BhavcopyError",
    "BhavcopyNotFound",
    "BhavcopySyncResult",
    "download_bhavcopy_text",
    "fetch_bhavcopy",
    "parse_bhavcopy_csv",
    "sync_bhavcopy",
]

BHAVCOPY_URL = (
    "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{ddmmyyyy}.csv"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/csv,application/octet-stream,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

# Raw NSE column -> our canonical column. DATE1 is handled separately.
_COLUMN_MAP = {
    "SYMBOL": "symbol",
    "SERIES": "series",
    "PREV_CLOSE": "prev_close",
    "OPEN_PRICE": "open",
    "HIGH_PRICE": "high",
    "LOW_PRICE": "low",
    "LAST_PRICE": "last_price",
    "CLOSE_PRICE": "close",
    "AVG_PRICE": "avg_price",
    "TTL_TRD_QNTY": "volume",
    "TURNOVER_LACS": "turnover_lacs",
    "NO_OF_TRADES": "trades",
    "DELIV_QTY": "delivery_qty",
    "DELIV_PER": "delivery_pct",
}
_NUMERIC_OUT = [
    canon for raw, canon in _COLUMN_MAP.items() if raw not in {"SYMBOL", "SERIES"}
]


class BhavcopyError(RuntimeError):
    """Network or parse failure while fetching bhavcopy data."""


class BhavcopyNotFound(BhavcopyError):
    """The archive has no file for the requested date (404)."""


@dataclass
class BhavcopySyncResult:
    requested_dates: list[str] = field(default_factory=list)
    fetched_dates: list[str] = field(default_factory=list)
    skipped_existing: list[str] = field(default_factory=list)
    missing_dates: list[str] = field(default_factory=list)
    failed_dates: list[str] = field(default_factory=list)
    rows_written: int = 0


def parse_bhavcopy_csv(text: str, *, expected=None) -> pd.DataFrame:
    """Parse the text of one ``sec_bhavdata_full`` file into canonical rows.

    Handles the quirks of the real file: leading/trailing spaces in headers and
    cells, ``-`` for missing numbers, and occasional repeated header lines.
    """

    cleaned = text.lstrip("\ufeff")
    raw = pd.read_csv(
        io.StringIO(cleaned), dtype=str, keep_default_na=False, na_values=[]
    )
    raw.columns = [str(c).strip() for c in raw.columns]

    missing = [
        c for c in ("SYMBOL", "SERIES", "DATE1", *_COLUMN_MAP) if c not in raw.columns
    ]
    if missing:
        raise BhavcopyError(f"bhavcopy file is missing columns: {missing}")

    for col in raw.columns:
        raw[col] = raw[col].astype(str).str.strip()

    # Drop blank lines and repeated header rows.
    raw = raw.loc[(raw["SYMBOL"] != "") & (raw["SYMBOL"].str.upper() != "SYMBOL")]
    if raw.empty:
        raise BhavcopyError("bhavcopy file has no data rows")

    out = pd.DataFrame(index=raw.index)
    out["symbol"] = raw["SYMBOL"]
    out["series"] = raw["SERIES"]
    out["date"] = pd.to_datetime(
        raw["DATE1"], format="%d-%b-%Y", errors="coerce"
    ).astype("datetime64[ns]")
    for raw_col, canon in _COLUMN_MAP.items():
        if raw_col in {"SYMBOL", "SERIES"}:
            continue
        out[canon] = pd.to_numeric(
            raw[raw_col].replace({"-": np.nan, "": np.nan}), errors="coerce"
        )
    out["source"] = "nse_bhavcopy"

    if expected is not None and not out["date"].eq(pd.Timestamp(expected)).all():
        raise BhavcopyError(f"Archive date mismatch for {expected}")
    out = out.dropna(subset=["date"]).reset_index(drop=True)
    if out.empty:
        raise BhavcopyError("bhavcopy file has no rows with a valid date")
    return out.loc[:, TABLES["bhavcopy_bars"]]


def download_bhavcopy_text(
    session_date: date,
    *,
    http=None,
    timeout: float = 30.0,
) -> str:
    """Download the raw CSV text for one session."""

    import requests  # local import keeps module import light and patchable

    client = http if http is not None else requests
    url = BHAVCOPY_URL.format(ddmmyyyy=session_date.strftime("%d%m%Y"))
    try:
        response = client.get(url, headers=HEADERS, timeout=timeout)
    except Exception as exc:  # requests.RequestException and friends
        raise BhavcopyError(
            f"bhavcopy request failed for {session_date}: {exc}"
        ) from exc

    status = getattr(response, "status_code", None)
    if status == 404:
        raise BhavcopyNotFound(f"no bhavcopy archive for {session_date} ({url})")
    if status is not None and status >= 400:
        raise BhavcopyError(
            f"bhavcopy request for {session_date} returned HTTP {status}"
        )
    content = getattr(response, "content", None)
    if content is not None:
        return content.decode("utf-8", errors="replace")
    return response.text


def fetch_bhavcopy(
    session_date: date, *, http=None, timeout: float = 30.0
) -> pd.DataFrame:
    """Download and parse one session's bhavcopy."""

    return parse_bhavcopy_csv(
        download_bhavcopy_text(session_date, http=http, timeout=timeout),
        expected=session_date,
    )


def sync_bhavcopy(
    store: ParquetStore,
    calendar: TradingCalendar,
    end: date | pd.Timestamp,
    lookback_sessions: int,
    *,
    sleep_seconds: float = 0.25,
    http=None,
    timeout: float = 30.0,
    max_retries: int = 2,
    log: Callable[[str], None] | None = None,
) -> BhavcopySyncResult:
    """Fetch the last ``lookback_sessions`` sessions up to ``end`` into the store.

    Already-stored dates are skipped, so re-running is cheap. Raw CSV text is
    saved under ``data/raw/bhavcopy/`` for audit.
    """

    result = BhavcopySyncResult()
    if lookback_sessions <= 0:
        return result

    sessions = calendar.between(None, pd.Timestamp(end))
    sessions = sessions[-lookback_sessions:]
    result.requested_dates = [str(pd.Timestamp(s).date()) for s in sessions]

    existing = (
        store.read("bhavcopy_bars", use_cache=False)
        if store.exists("bhavcopy_bars")
        else empty_table("bhavcopy_bars")
    )
    existing_dates = {pd.Timestamp(d) for d in existing["date"].unique()}

    raw_dir = store.raw_dir / "bhavcopy"
    new_parts: list[pd.DataFrame] = []

    for session in sessions:
        session = pd.Timestamp(session)
        day_str = str(session.date())
        if session in existing_dates:
            result.skipped_existing.append(day_str)
            continue

        text: str | None = None
        last_error: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                text = download_bhavcopy_text(
                    session.date(), http=http, timeout=timeout
                )
                break
            except BhavcopyNotFound:
                result.missing_dates.append(day_str)
                last_error = None
                break
            except BhavcopyError as exc:
                last_error = exc
                if attempt < max_retries:
                    time.sleep(sleep_seconds + 0.5 * (attempt + 1))
        if text is None:
            if last_error is not None:
                result.failed_dates.append(day_str)
                if log is not None:
                    log(f"  bhavcopy {day_str}: {last_error}")
            continue

        try:
            frame = parse_bhavcopy_csv(text, expected=session)
        except BhavcopyError as exc:
            result.failed_dates.append(day_str)
            if log is not None:
                log(f"  bhavcopy {day_str}: parse failed: {exc}")
            continue

        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / f"sec_bhavdata_full_{session.strftime('%d%m%Y')}.csv").write_text(
            text, encoding="utf-8"
        )
        new_parts.append(frame)
        existing_dates.add(session)
        result.fetched_dates.append(day_str)
        if log is not None:
            log(f"  bhavcopy {day_str}: {len(frame)} rows")
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)

    if new_parts:
        combined = pd.concat([existing, *new_parts], ignore_index=True)
        combined = combined.drop_duplicates(subset=["symbol", "date"], keep="last")
        combined = combined.sort_values(["date", "symbol"]).reset_index(drop=True)
        store.write("bhavcopy_bars", combined)
        result.rows_written = len(combined)
    return result
