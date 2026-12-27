"""Official NSE daily all-indices snapshot loader (used to fill index gaps).

The NSE publishes one CSV per session at

    https://nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv

with open/high/low/close for every index. Yahoo's index series (``^NSEI``,
``^CRSLDX``) occasionally miss real sessions, so after the trading calendar
is established we fill each missing session from this official archive.

Archive quirks handled here:
- Old files (2015) call the benchmark "CNX Nifty" / "CNX 500" and use
  ``DD/MM/YYYY`` dates; newer files use "Nifty 50" / "Nifty 500" and ``DD-MM-YYYY``.
- The archive can serve a stale file for a holiday/non-session date, so parsed
  rows are accepted only when the file's own date equals the requested session.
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

__all__ = [
    "IndexArchiveError",
    "IndexArchiveNotFound",
    "IndexGapFillResult",
    "INDEX_CLOSE_ALL_URL",
    "NSE_INDEX_ALIASES",
    "download_index_snapshot_text",
    "fill_index_gaps",
    "parse_index_snapshot_csv",
]

INDEX_CLOSE_ALL_URL = (
    "https://nsearchives.nseindia.com/content/indices/ind_close_all_{ddmmyyyy}.csv"
)

# Our index name -> names used by NSE across the years.
NSE_INDEX_ALIASES: dict[str, tuple[str, ...]] = {
    "NIFTY50": ("Nifty 50", "CNX Nifty"),
    "NIFTY500": ("Nifty 500", "CNX 500"),
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/csv,application/octet-stream,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

_COLUMNS = {
    "Index Name": "index_name",
    "Index Date": "date",
    "Open Index Value": "open",
    "High Index Value": "high",
    "Low Index Value": "low",
    "Closing Index Value": "close",
    "Volume": "volume",
}


class IndexArchiveError(RuntimeError):
    """Network or parse failure while reading the NSE index archive."""


class IndexArchiveNotFound(IndexArchiveError):
    """No archive file for the requested date (404)."""


@dataclass
class IndexGapFillResult:
    filled: dict[str, list[str]] = field(default_factory=dict)
    unavailable: dict[str, list[str]] = field(default_factory=dict)
    fetched_dates: list[str] = field(default_factory=list)


def _parse_nse_date(value: pd.Series) -> pd.Series:
    """Parse NSE dates that appear as DD-MM-YYYY or DD/MM/YYYY."""

    text = value.astype(str).str.strip()
    parsed = pd.to_datetime(text, format="%d-%m-%Y", errors="coerce")
    alt = pd.to_datetime(text, format="%d/%m/%Y", errors="coerce")
    return parsed.fillna(alt)


def parse_index_snapshot_csv(text: str, *, day: date | None = None) -> pd.DataFrame:
    """Parse one ``ind_close_all`` file into tidy index rows.

    Returns columns ``index_name, date, open, high, low, close, volume``.
    If ``day`` is given, only rows whose own date equals ``day`` are returned
    (protects against stale archive files).
    """

    cleaned = text.lstrip("\ufeff")
    raw = pd.read_csv(
        io.StringIO(cleaned), dtype=str, keep_default_na=False, na_values=[]
    )
    raw.columns = [str(c).strip() for c in raw.columns]
    missing = [c for c in _COLUMNS if c not in raw.columns]
    if missing:
        raise IndexArchiveError(f"index snapshot is missing columns: {missing}")

    out = pd.DataFrame(
        {
            "index_name": raw["Index Name"].astype(str).str.strip(),
            "date": _parse_nse_date(raw["Index Date"]),
        }
    )
    for raw_col in (
        "Open Index Value",
        "High Index Value",
        "Low Index Value",
        "Closing Index Value",
        "Volume",
    ):
        canon = _COLUMNS[raw_col]
        out[canon] = pd.to_numeric(
            raw[raw_col].astype(str).str.strip().replace({"-": np.nan, "": np.nan}),
            errors="coerce",
        )
    out = out.dropna(subset=["date"])
    out["date"] = out["date"].astype("datetime64[ns]")
    if day is not None:
        out = out.loc[out["date"] == pd.Timestamp(day)]
    out["volume"] = out["volume"].fillna(0.0)
    return out.reset_index(drop=True)


def download_index_snapshot_text(
    session_date: date, *, http=None, timeout: float = 30.0
) -> str:
    """Download raw CSV text of the all-indices snapshot for one session."""

    import requests

    client = http if http is not None else requests
    url = INDEX_CLOSE_ALL_URL.format(ddmmyyyy=session_date.strftime("%d%m%Y"))
    try:
        response = client.get(url, headers=HEADERS, timeout=timeout)
    except Exception as exc:  # requests.RequestException and friends
        raise IndexArchiveError(
            f"index snapshot request failed for {session_date}: {exc}"
        ) from exc
    status = getattr(response, "status_code", None)
    if status == 404:
        raise IndexArchiveNotFound(f"no index snapshot archive for {session_date}")
    if status is not None and status >= 400:
        raise IndexArchiveError(
            f"index snapshot for {session_date} returned HTTP {status}"
        )
    content = getattr(response, "content", None)
    if content is not None:
        return content.decode("utf-8", errors="replace")
    return response.text


def fill_index_gaps(
    index_bars: pd.DataFrame,
    calendar: TradingCalendar,
    *,
    http=None,
    timeout: float = 30.0,
    sleep_seconds: float = 0.2,
    max_retries: int = 1,
    log: Callable[[str], None] | None = None,
) -> tuple[pd.DataFrame, IndexGapFillResult]:
    """Fill missing index sessions from the official NSE all-indices archive.

    Only sessions inside each index's existing ``[first_date, last_date]``
    range are considered. Every successfully added row gets
    ``source = "nse_ind_close_all"``. Missing dates that the archive cannot
    supply are reported in ``result.unavailable`` and left out (quality checks
    will keep warning about them).
    """

    result = IndexGapFillResult()
    if index_bars.empty:
        return index_bars, result

    sessions = calendar.sessions
    new_rows: list[pd.DataFrame] = []
    snapshot_cache: dict[pd.Timestamp, pd.DataFrame | None] = {}

    def load_snapshot(session: pd.Timestamp) -> pd.DataFrame | None:
        if session in snapshot_cache:
            return snapshot_cache[session]
        text: str | None = None
        for attempt in range(max_retries + 1):
            try:
                text = download_index_snapshot_text(
                    session.date(), http=http, timeout=timeout
                )
                break
            except IndexArchiveNotFound:
                text = None
                break
            except IndexArchiveError as exc:
                if attempt >= max_retries:
                    if log is not None:
                        log(f"  index snapshot {session.date()}: {exc}")
                else:
                    time.sleep(sleep_seconds + 0.3 * (attempt + 1))
        if text is None:
            snapshot_cache[session] = None
            return None
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)
        try:
            snapshot = parse_index_snapshot_csv(text, day=session.date())
        except IndexArchiveError as exc:
            if log is not None:
                log(f"  index snapshot {session.date()}: parse failed: {exc}")
            snapshot = None
        snapshot_cache[session] = snapshot
        result.fetched_dates.append(str(session.date()))
        return snapshot

    for index_name in sorted(index_bars["index"].unique()):
        present = pd.DatetimeIndex(
            index_bars.loc[index_bars["index"] == index_name, "date"]
        )
        if present.empty:
            continue
        # Sessions from the start of the calendar up to the index's last bar.
        # (An index that starts later than the calendar gets flagged by the
        # quality checks if those older sessions cannot be filled.)
        last = present.max()
        missing = sessions[sessions <= last].difference(present)
        aliases = NSE_INDEX_ALIASES.get(index_name, (index_name,))
        filled: list[str] = []
        unavailable: list[str] = []
        for session in missing:
            snapshot = load_snapshot(pd.Timestamp(session))
            if snapshot is None:
                unavailable.append(str(session.date()))
                continue
            match = snapshot.loc[snapshot["index_name"].isin(aliases)]
            if match.empty or pd.isna(match["close"].iloc[0]):
                unavailable.append(str(session.date()))
                continue
            row = match.iloc[0]
            new_rows.append(
                pd.DataFrame(
                    [
                        {
                            "index": index_name,
                            "date": pd.Timestamp(session).normalize(),
                            "open": float(row["open"]),
                            "high": float(row["high"]),
                            "low": float(row["low"]),
                            "close": float(row["close"]),
                            "volume": float(row["volume"]),
                            "source": "nse_ind_close_all",
                        }
                    ]
                )
            )
            filled.append(str(session.date()))
        if filled:
            result.filled[index_name] = filled
        if unavailable:
            result.unavailable[index_name] = unavailable

    if not new_rows:
        return index_bars, result

    combined = pd.concat([index_bars, *new_rows], ignore_index=True)
    combined = combined.drop_duplicates(subset=["index", "date"], keep="last")
    combined = combined.sort_values(["index", "date"]).reset_index(drop=True)
    return combined, result
