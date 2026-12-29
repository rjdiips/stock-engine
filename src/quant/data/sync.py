"""Orchestration for ``quant data sync``.

Pipeline:

    universe snapshot -> yfinance (stocks + indices + actions)
                      -> Parquet store (bars, index_bars, corporate_actions,
                         instruments, calendar)
                      -> NSE bhavcopy (recent sessions, cross-check source)
                      -> sync manifest (data/raw/sync_manifest.json)
"""

from __future__ import annotations

import json
import platform
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from importlib import metadata
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from quant.config import DataConfig, load_data_config
from quant.data.adjustments import OHLC, future_split_factor
from quant.data.calendar import TradingCalendar, session_votes
from quant.data.schema import TABLES
from quant.data.sources.bhavcopy import sync_bhavcopy
from quant.data.sources.nse_indices import fill_index_gaps
from quant.data.sources.yfinance_source import (
    fetch_daily,
    latest_complete_session_cutoff,
)
from quant.data.store import ParquetStore

__all__ = ["SyncSummary", "load_universe_instruments", "sync_data"]

IST = ZoneInfo("Asia/Kolkata")


@dataclass
class SyncSummary:
    started_at: str
    finished_at: str
    requested_start: str
    requested_end: str | None
    effective_end: str
    universe_name: str
    universe_as_of: str
    universe_survivorship_bias: bool
    n_symbols: int
    n_symbols_fetched: int
    failed_symbols: list[str] = field(default_factory=list)
    n_bar_rows: int = 0
    first_bar_date: str | None = None
    last_bar_date: str | None = None
    indices: list[str] = field(default_factory=list)
    n_index_rows: int = 0
    n_dividends: int = 0
    n_splits: int = 0
    dropped_non_session_bars: int = 0
    dropped_non_session_index_bars: int = 0
    dropped_non_session_actions: int = 0
    calendar_min_votes: int = 2
    excluded_candidate_dates: list[str] = field(default_factory=list)
    index_gaps_filled: dict[str, list[str]] = field(default_factory=dict)
    index_gaps_unavailable: dict[str, list[str]] = field(default_factory=dict)
    calendar_sessions: int = 0
    calendar_first: str | None = None
    calendar_last: str | None = None
    bhavcopy_requested: int = 0
    bhavcopy_fetched: list[str] = field(default_factory=list)
    bhavcopy_skipped: list[str] = field(default_factory=list)
    bhavcopy_missing: list[str] = field(default_factory=list)
    bhavcopy_failed: list[str] = field(default_factory=list)
    table_rows: dict[str, int] = field(default_factory=dict)
    checksums: dict[str, str] = field(default_factory=dict)


def load_universe_instruments(path: Path) -> pd.DataFrame:
    """Read a committed NSE index-constituent CSV into the ``instruments`` schema."""

    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    raw.columns = [str(c).strip() for c in raw.columns]
    rename = {
        "Company Name": "name",
        "Industry": "industry",
        "Symbol": "symbol",
        "Series": "series",
        "ISIN Code": "isin",
    }
    missing = [c for c in rename if c not in raw.columns]
    if missing:
        raise ValueError(f"universe file {path} is missing columns: {missing}")
    out = (
        raw.rename(columns=rename)
        .loc[:, ["symbol", "name", "industry", "series", "isin"]]
        .copy()
    )
    for col in out.columns:
        out[col] = out[col].astype(str).str.strip()
    out["symbol"] = out["symbol"].str.upper()
    out = out.loc[out["symbol"] != ""].reset_index(drop=True)
    if out.empty:
        raise ValueError(f"universe file {path} has no symbols")
    duplicated = out.loc[out["symbol"].duplicated(), "symbol"].tolist()
    if duplicated:
        raise ValueError(f"universe file {path} has duplicate symbols: {duplicated}")
    out["source"] = "nse_index_constituents_snapshot"
    return out


def _package_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def sync_data(
    root: str | Path,
    *,
    config: DataConfig | None = None,
    start: date | None = None,
    end: date | None = None,
    bhavcopy_sessions: int | None = None,
    now_ist: datetime | None = None,
    include_bhavcopy: bool = True,
    log: Callable[[str], None] | None = None,
    http=None,
) -> SyncSummary:
    """Download, validate and store the NSE daily dataset.

    ``start``/``end``/``bhavcopy_sessions`` override the config file. ``end`` is
    inclusive and is capped at the latest session that can be considered final
    (see ``latest_complete_session_cutoff``) so today's half-formed bar is
    never written to the store.
    """

    say = log or (lambda _msg: None)
    config = config or load_data_config()
    store = ParquetStore(root)

    now = now_ist or datetime.now(IST)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    else:
        now = now.astimezone(IST)

    started_at = now.isoformat(timespec="seconds")
    cutoff = latest_complete_session_cutoff(now)

    requested_start = start or config.start
    requested_end = end or config.end
    effective_end = min(requested_end or cutoff, cutoff)
    if effective_end < requested_start:
        raise ValueError(
            f"effective end date {effective_end} is before start date {requested_start}"
        )

    instruments = load_universe_instruments(config.universe.file)
    symbols = instruments["symbol"].tolist()
    say(
        f"Universe '{config.universe.name}': {len(symbols)} symbols "
        f"(snapshot as of {config.universe.as_of}"
        f"{', survivorship-biased' if config.universe.survivorship_bias else ''})"
    )

    say(f"Fetching daily bars {requested_start} .. {now.date()} from Yahoo Finance ...")
    fetched = fetch_daily(symbols, config.indices, requested_start, now.date())
    if fetched.bars.empty:
        raise RuntimeError("Yahoo Finance returned no stock bars; nothing to store")
    # Even a historical Yahoo request uses today's split units. Undo splits
    # outside the stored window before discarding later (possibly live) rows.
    limit = pd.Timestamp(effective_end)
    fetched.bars = fetched.bars.loc[fetched.bars.date <= limit].copy()
    fetched.index_bars = fetched.index_bars.loc[fetched.index_bars.date <= limit].copy()
    later = fetched.actions.loc[fetched.actions.ex_date > limit]
    fetched.actions = fetched.actions.loc[fetched.actions.ex_date <= limit].copy()
    if later.type.eq("split").any():
        scale = future_split_factor(fetched.bars, later)
        for column in (*OHLC, "adj_close"):
            fetched.bars[column] *= scale
        fetched.bars["volume"] /= scale
        div = fetched.actions.type.eq("dividend")
        dates = fetched.actions.loc[div].rename(columns={"ex_date": "date"})
        fetched.actions.loc[div, "value"] *= future_split_factor(dates, later)

    missing_indices = (set(config.indices) | {"NIFTY50"}) - set(
        fetched.index_bars["index"]
    )
    if missing_indices:
        raise RuntimeError(f"Missing indices: {sorted(missing_indices)}")

    # Build the trading calendar by majority vote across three sources: the
    # NIFTY 50 index, the NIFTY 500 index and stock bars. Yahoo's NIFTY 50
    # series misses some real sessions (e.g. 1-Jan-2019, Muhurat days) and some
    # stock series carry a phantom bar on a real exchange holiday
    # (15-Jan-2026). A date present in at least two sources is a session;
    # one-source dates (Muhurat sessions, phantom bars) are excluded.
    sources: dict[str, pd.DatetimeIndex] = {
        "stocks": pd.DatetimeIndex(fetched.bars["date"].unique()),
    }
    for index_name, grp in fetched.index_bars.groupby("index"):
        sources[str(index_name)] = pd.DatetimeIndex(grp["date"].unique())
    votes = session_votes(sources)
    min_votes = 2
    calendar = TradingCalendar.from_sessions(votes.index[votes >= min_votes])
    excluded = votes[votes < min_votes]
    if not excluded.empty:
        listed = ", ".join(
            f"{day.date()} ({int(count)}/{len(sources)})"
            for day, count in excluded.items()
        )
        say(
            f"  excluded {len(excluded)} candidate date(s) present in fewer than "
            f"{min_votes}/{len(sources)} sources: {listed}"
        )
    sessions = calendar.sessions

    stock_rows_before = len(fetched.bars)
    fetched.bars = fetched.bars.loc[fetched.bars["date"].isin(sessions)].reset_index(
        drop=True
    )
    index_rows_before = len(fetched.index_bars)
    fetched.index_bars = fetched.index_bars.loc[
        fetched.index_bars["date"].isin(sessions)
    ].reset_index(drop=True)
    action_rows_before = len(fetched.actions)
    fetched.actions = fetched.actions.loc[
        fetched.actions["ex_date"].isin(sessions)
    ].reset_index(drop=True)
    dropped_stock = stock_rows_before - len(fetched.bars)
    dropped_index = index_rows_before - len(fetched.index_bars)
    dropped_actions = action_rows_before - len(fetched.actions)
    if dropped_stock or dropped_index or dropped_actions:
        say(
            "  dropped non-session rows: "
            f"stocks={dropped_stock}, indices={dropped_index}, actions={dropped_actions}"
        )

    missing_symbols = set(symbols) - set(fetched.bars.symbol)
    if missing_symbols:
        raise RuntimeError(
            f"Missing stock bars: {sorted(missing_symbols)}. Store unchanged."
        )

    # Yahoo's index series miss a few real sessions; fill them from NSE's
    # official daily all-indices archive.
    fetched.index_bars, gap_fill = fill_index_gaps(
        fetched.index_bars, calendar, log=say, http=http
    )
    for index_name, dates in gap_fill.filled.items():
        say(
            f"  filled {len(dates)} missing {index_name} session(s) from NSE archive: {dates}"
        )
    for index_name, dates in gap_fill.unavailable.items():
        say(f"  warning: could not fill {len(dates)} {index_name} session(s): {dates}")

    store.write("bars", fetched.bars)
    store.write("index_bars", fetched.index_bars)
    store.write("corporate_actions", fetched.actions)
    store.write("instruments", instruments)
    store.write("calendar", calendar.to_frame())

    if include_bhavcopy:
        sessions = (
            config.bhavcopy_lookback_sessions
            if bhavcopy_sessions is None
            else bhavcopy_sessions
        )
        say(
            f"Fetching NSE bhavcopy for the last {sessions} session(s) up to {effective_end} ..."
        )
        bhav = sync_bhavcopy(
            store,
            calendar,
            effective_end,
            sessions,
            log=say,
            http=http,
        )
    else:
        from quant.data.sources.bhavcopy import BhavcopySyncResult

        bhav = BhavcopySyncResult()
        if not store.exists("bhavcopy_bars"):
            store.write("bhavcopy_bars", pd.DataFrame(columns=TABLES["bhavcopy_bars"]))

    bars = store.read("bars")
    diffs = (
        int((fetched.actions["type"] == "dividend").sum())
        if not fetched.actions.empty
        else 0
    )
    splits = (
        int((fetched.actions["type"] == "split").sum())
        if not fetched.actions.empty
        else 0
    )

    summary = SyncSummary(
        started_at=started_at,
        finished_at=datetime.now(IST).isoformat(timespec="seconds"),
        requested_start=str(requested_start),
        requested_end=None if requested_end is None else str(requested_end),
        effective_end=str(effective_end),
        universe_name=config.universe.name,
        universe_as_of=str(config.universe.as_of),
        universe_survivorship_bias=config.universe.survivorship_bias,
        n_symbols=len(symbols),
        n_symbols_fetched=int(bars["symbol"].nunique()),
        failed_symbols=list(fetched.failed),
        n_bar_rows=len(bars),
        first_bar_date=None if bars.empty else str(bars["date"].min().date()),
        last_bar_date=None if bars.empty else str(bars["date"].max().date()),
        indices=sorted(fetched.index_bars["index"].unique().tolist()),
        n_index_rows=len(fetched.index_bars),
        n_dividends=diffs,
        n_splits=splits,
        dropped_non_session_bars=dropped_stock,
        dropped_non_session_index_bars=dropped_index,
        dropped_non_session_actions=dropped_actions,
        calendar_min_votes=min_votes,
        excluded_candidate_dates=[str(day.date()) for day in excluded.index],
        index_gaps_filled=gap_fill.filled,
        index_gaps_unavailable=gap_fill.unavailable,
        calendar_sessions=len(calendar),
        calendar_first=str(calendar.first.date()),
        calendar_last=str(calendar.last.date()),
        bhavcopy_requested=len(bhav.requested_dates),
        bhavcopy_fetched=list(bhav.fetched_dates),
        bhavcopy_skipped=list(bhav.skipped_existing),
        bhavcopy_missing=list(bhav.missing_dates),
        bhavcopy_failed=list(bhav.failed_dates),
        table_rows={name: len(store.read(name)) for name in store.tables()},
        checksums=store.checksums(),
    )

    manifest = asdict(summary)
    manifest["environment"] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "quant": _package_version("quant"),
        "pandas": _package_version("pandas"),
        "numpy": _package_version("numpy"),
        "pyarrow": _package_version("pyarrow"),
        "yfinance": _package_version("yfinance"),
    }
    manifest["config"] = {
        "universe_file": str(config.universe.file),
        "indices": dict(config.indices),
        "bhavcopy_lookback_sessions": (
            config.bhavcopy_lookback_sessions
            if bhavcopy_sessions is None
            else bhavcopy_sessions
        ),
    }
    store.raw_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = store.raw_dir / "sync_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    say(f"Stored tables in {store.processed_dir}")
    return summary
