from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from builders import make_bars, make_index_bars

import quant.data.sync as sync_mod
from quant.config import DataConfig, UniverseConfig
from quant.data.sources.nse_indices import IndexGapFillResult
from quant.data.sources.yfinance_source import IST, YahooFetchResult
from quant.data.store import ParquetStore
from quant.data.sync import sync_data

SESSIONS = pd.bdate_range("2024-01-01", periods=4)  # Mon 1 Jan .. Thu 4 Jan
PHANTOM = pd.Timestamp(
    "2024-01-05"
)  # Friday: only stocks show a bar -> must be rejected


def _write_universe(path: Path) -> Path:
    path.write_text(
        "Company Name,Industry,Symbol,Series,ISIN Code\n"
        "Alpha Ltd,Test,AAA,EQ,INE000A01001\n"
        "Beta Ltd,Test,BBB,EQ,INE000B01002\n",
        encoding="utf-8",
    )
    return path


def _config(universe_file: Path) -> DataConfig:
    return DataConfig(
        start=date(2024, 1, 1),
        end=None,
        universe=UniverseConfig(
            name="test",
            file=universe_file,
            as_of=date(2024, 1, 10),
            survivorship_bias=True,
        ),
        indices={"NIFTY50": "^NSEI", "NIFTY500": "^CRSLDX"},
        bhavcopy_lookback_sessions=0,
    )


def _fake_fetch_result() -> YahooFetchResult:
    bars = []
    for symbol, start in (("AAA", 100.0), ("BBB", 200.0)):
        part = make_bars(symbol, SESSIONS, start=start)
        phantom = make_bars(symbol, [PHANTOM], start=start * 1.05)
        bars.append(pd.concat([part, phantom], ignore_index=True))
    bars = pd.concat(bars, ignore_index=True)

    # NIFTY50 misses SESSIONS[1]; NIFTY500 has all four -> quorum keeps SESSIONS[1].
    # PHANTOM is present only in stock bars -> quorum (2 of 3) rejects it.
    index_bars = pd.concat(
        [
            make_index_bars("NIFTY50", SESSIONS[[0, 2, 3]], start=20000.0),
            make_index_bars("NIFTY500", SESSIONS, start=18000.0),
        ],
        ignore_index=True,
    )
    actions = pd.DataFrame(
        {
            "symbol": ["AAA", "BBB"],
            "ex_date": [SESSIONS[2], PHANTOM],
            "type": ["dividend", "dividend"],
            "value": [1.0, 1.5],
            "source": ["yfinance", "yfinance"],
        }
    )
    return YahooFetchResult(
        bars=bars, index_bars=index_bars, actions=actions, failed=[]
    )


def test_sync_uses_majority_vote_calendar_and_filters_phantom_rows(
    tmp_path, monkeypatch
):
    universe_file = _write_universe(tmp_path / "universe.csv")
    monkeypatch.setattr(sync_mod, "fetch_daily", lambda *a, **k: _fake_fetch_result())

    def fake_fill(index_bars, calendar, **kwargs):
        assert len(calendar) == 4
        return index_bars, IndexGapFillResult()

    monkeypatch.setattr(sync_mod, "fill_index_gaps", fake_fill)

    logs: list[str] = []
    now_ist = datetime(2024, 1, 8, 17, 0, tzinfo=IST)  # Monday after close
    root = tmp_path / "data"
    summary = sync_data(
        root,
        config=_config(universe_file),
        include_bhavcopy=False,
        now_ist=now_ist,
        log=logs.append,
    )

    # Calendar: 4 sessions; the single-source phantom Friday is excluded.
    assert summary.calendar_sessions == 4
    assert summary.calendar_first == "2024-01-01"
    assert summary.calendar_last == "2024-01-04"
    assert summary.excluded_candidate_dates == ["2024-01-05"]
    assert summary.dropped_non_session_bars == 2
    assert summary.dropped_non_session_actions == 1
    assert summary.dropped_non_session_index_bars == 0
    assert summary.effective_end == "2024-01-08"

    # Stores: phantom rows and the phantom-day dividend are gone.
    store = ParquetStore(root)
    bars = store.read("bars")
    assert len(bars) == 8
    assert bars["date"].max() == pd.Timestamp(SESSIONS[3])
    assert PHANTOM not in set(bars["date"])
    assert len(store.read("calendar")) == 4
    assert list(store.read("corporate_actions")["symbol"]) == ["AAA"]
    assert store.read("corporate_actions")["ex_date"].iloc[0] == pd.Timestamp(
        SESSIONS[2]
    )
    assert len(store.read("instruments")) == 2
    assert store.read("bhavcopy_bars").empty
    # NIFTY50 SESSIONS[1] stays missing because gap-fill was stubbed out.
    n50 = store.read("index_bars").query("index == 'NIFTY50'")
    assert len(n50) == 3

    manifest = json.loads(
        (root / "raw" / "sync_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["calendar_sessions"] == 4
    assert manifest["excluded_candidate_dates"] == ["2024-01-05"]
    assert manifest["calendar_min_votes"] == 2
    assert "pandas" in manifest["environment"]
    assert any("excluded 1 candidate date" in line for line in logs)


def test_sync_rejects_end_before_start(tmp_path):
    universe_file = _write_universe(tmp_path / "universe.csv")
    with pytest.raises(ValueError):
        sync_data(
            tmp_path / "data",
            config=_config(universe_file),
            start=date(2024, 2, 1),
            end=date(2024, 1, 1),
            include_bhavcopy=False,
            now_ist=datetime(2024, 3, 1, 17, 0, tzinfo=IST),
        )


def test_sync_raises_when_no_stock_bars_come_back(tmp_path, monkeypatch):
    universe_file = _write_universe(tmp_path / "universe.csv")
    empty = YahooFetchResult(
        bars=pd.DataFrame(),
        index_bars=pd.DataFrame(),
        actions=pd.DataFrame(),
        failed=["AAA", "BBB"],
    )
    monkeypatch.setattr(sync_mod, "fetch_daily", lambda *a, **k: empty)
    with pytest.raises(RuntimeError):
        sync_data(
            tmp_path / "data",
            config=_config(universe_file),
            include_bhavcopy=False,
            now_ist=datetime(2024, 1, 8, 17, 0, tzinfo=IST),
        )


def test_sync_end_to_end_with_fake_http(tmp_path, monkeypatch):
    """Full sync incl. bhavcopy and index gap-fill against a fake HTTP layer."""

    universe_file = _write_universe(tmp_path / "universe.csv")
    monkeypatch.setattr(sync_mod, "fetch_daily", lambda *a, **k: _fake_fetch_result())

    from test_sources import FakeHttp, FakeResponse, _bhavcopy_text, _snapshot_text

    from quant.data.sources import bhavcopy as bh
    from quant.data.sources import nse_indices as ni

    routes = {}
    # bhavcopy for the 4 sessions (lookback=4)
    for session in SESSIONS:
        url = bh.BHAVCOPY_URL.format(ddmmyyyy=session.strftime("%d%m%Y"))
        row = f"AAA, EQ, {session.strftime('%d-%b-%Y')}, 100, 100, 101, 99, 100.5, 100.5, 100.5, 1000, 1.0, 10, 500, 50"
        routes[url] = FakeResponse(200, _bhavcopy_text(row))
    # index snapshot for the session NIFTY50 is missing
    missing = pd.Timestamp(SESSIONS[1])
    snap_url = ni.INDEX_CLOSE_ALL_URL.format(ddmmyyyy=missing.strftime("%d%m%Y"))
    routes[snap_url] = FakeResponse(
        200, _snapshot_text([("Nifty 50", missing.strftime("%d-%m-%Y"), 20500.0)])
    )
    http = FakeHttp(routes)

    summary = sync_data(
        tmp_path / "data",
        config=_config(universe_file),
        bhavcopy_sessions=4,
        now_ist=datetime(2024, 1, 8, 17, 0, tzinfo=IST),
        http=http,
    )
    store = ParquetStore(tmp_path / "data")
    assert len(summary.bhavcopy_fetched) == 4
    assert summary.bhavcopy_failed == []
    assert len(store.read("bhavcopy_bars")) == 4
    assert summary.index_gaps_filled == {"NIFTY50": [str(missing.date())]}
    n50 = store.read("index_bars").query("index == 'NIFTY50'").sort_values("date")
    assert len(n50) == 4
    assert n50["close"].iloc[1] == pytest.approx(20500.0)
    assert n50["source"].iloc[1] == "nse_ind_close_all"


def test_partial_download_preserves_store(tmp_path, monkeypatch):
    data = _fake_fetch_result()
    data.bars = data.bars.query("symbol == 'AAA'")
    monkeypatch.setattr(sync_mod, "fetch_daily", lambda *args: data)
    monkeypatch.setattr(
        sync_mod,
        "fill_index_gaps",
        lambda frame, *a, **kw: (frame, IndexGapFillResult()),
    )
    store = ParquetStore(tmp_path)
    store.write("bars", make_bars("BBB"))
    original = store.checksums()
    with pytest.raises(RuntimeError, match="BBB"):
        sync_data(
            tmp_path,
            config=_config(_write_universe(tmp_path / "u.csv")),
            include_bhavcopy=False,
        )
    assert store.checksums() == original


def test_historical_sync_undoes_later_split(tmp_path, monkeypatch):
    def fetch(symbols, indices, start, end):
        data = _fake_fetch_result()
        if end >= PHANTOM.date():
            data.actions.loc[2] = ["AAA", PHANTOM, "split", 2.0, "test"]
        return data

    monkeypatch.setattr(sync_mod, "fetch_daily", fetch)
    monkeypatch.setattr(
        sync_mod,
        "fill_index_gaps",
        lambda frame, *a, **kw: (frame, IndexGapFillResult()),
    )
    sync_data(
        tmp_path,
        config=_config(_write_universe(tmp_path / "u.csv")),
        end=SESSIONS[-1].date(),
        now_ist=datetime(2024, 1, 8, 17, tzinfo=IST),
        include_bhavcopy=False,
    )
    store = ParquetStore(tmp_path)
    assert store.read("bars").iloc[0].close == 200
    assert store.read("bars").iloc[0].volume == 500
    assert store.read("corporate_actions").value.tolist() == [2.0]
