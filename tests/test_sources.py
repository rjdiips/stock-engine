from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from builders import SESSIONS, build_clean_store, make_index_bars

from quant.data.calendar import TradingCalendar
from quant.data.schema import TABLES
from quant.data.sources import bhavcopy as bh
from quant.data.sources import nse_indices as ni
from quant.data.sources import yfinance_source as yfs

FIXTURE = Path(__file__).parent / "fixtures" / "bhavcopy_sample.csv"
BHAV_HEADER = (
    "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, "
    "CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER"
)


class FakeResponse:
    def __init__(self, status_code: int = 200, text: str = ""):
        self.status_code = status_code
        self.text = text
        self.content = text.encode("utf-8")


class FakeHttp:
    def __init__(self, routes: dict | None = None):
        self.routes = routes or {}
        self.calls: list[str] = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(url)
        resp = self.routes.get(url)
        if resp is None:
            return FakeResponse(404, "not found")
        if isinstance(resp, Exception):
            raise resp
        return resp


def _bhavcopy_text(*rows: str) -> str:
    return BHAV_HEADER + "\n" + "\n".join(rows) + "\n"


# ---------------------------------------------------------------------- bhavcopy


def test_parse_bhavcopy_fixture():
    frame = bh.parse_bhavcopy_csv(FIXTURE.read_text(encoding="utf-8"))
    assert list(frame.columns) == TABLES["bhavcopy_bars"]
    assert len(frame) == 3
    by_symbol = frame.set_index("symbol")

    rel = by_symbol.loc["RELIANCE"]
    assert rel["date"] == pd.Timestamp("2026-12-24")
    assert rel["series"] == "EQ"
    assert rel["close"] == pytest.approx(1512.50)
    assert rel["prev_close"] == pytest.approx(1500.00)
    assert rel["volume"] == pytest.approx(1_000_000)
    assert rel["delivery_pct"] == pytest.approx(40.0)
    assert rel["source"] == "nse_bhavcopy"

    # "-" cells become NaN (BE series has no delivery data).
    be = by_symbol.loc["21STCENMGM"]
    assert be["series"] == "BE"
    assert np.isnan(be["delivery_qty"]) and np.isnan(be["delivery_pct"])
    assert frame["date"].dtype == "datetime64[ns]"


def test_parse_bhavcopy_skips_repeated_headers_and_blank_rows():
    lines = FIXTURE.read_text(encoding="utf-8").splitlines()
    text = "\n".join([lines[0], lines[1], "", lines[0], lines[2], lines[3]])
    frame = bh.parse_bhavcopy_csv(text)
    assert list(frame["symbol"]) == ["RELIANCE", "INFY", "21STCENMGM"]


def test_parse_bhavcopy_missing_columns_raises():
    with pytest.raises(bh.BhavcopyError):
        bh.parse_bhavcopy_csv("SYMBOL,SERIES\nAAA,EQ\n")
    with pytest.raises(bh.BhavcopyError):
        bh.parse_bhavcopy_csv(BHAV_HEADER + "\n")


def test_fetch_bhavcopy_http_behaviour():
    text = FIXTURE.read_text(encoding="utf-8")
    url = bh.BHAVCOPY_URL.format(ddmmyyyy="24122026")
    http = FakeHttp({url: FakeResponse(200, text)})
    frame = bh.fetch_bhavcopy(date(2026, 12, 24), http=http)
    assert len(frame) == 3
    assert http.calls == [url]

    with pytest.raises(bh.BhavcopyNotFound):
        bh.fetch_bhavcopy(date(2026, 12, 25), http=FakeHttp({}))
    with pytest.raises(bh.BhavcopyError):
        bh.fetch_bhavcopy(
            date(2026, 12, 24), http=FakeHttp({url: FakeResponse(503, "oops")})
        )
    with pytest.raises(bh.BhavcopyError):
        bh.fetch_bhavcopy(
            date(2026, 12, 24), http=FakeHttp({url: ConnectionError("down")})
        )


def test_sync_bhavcopy_skips_existing_and_upserts_new(tmp_path):
    store = build_clean_store(tmp_path)  # has bhavcopy for the last 5 sessions
    calendar = TradingCalendar.from_sessions(SESSIONS)
    before = store.read("bhavcopy_bars")

    # Everything requested is already stored -> no network calls at all.
    http = FakeHttp({})
    result = bh.sync_bhavcopy(
        store, calendar, SESSIONS[-1], lookback_sessions=5, sleep_seconds=0, http=http
    )
    assert result.fetched_dates == []
    assert len(result.skipped_existing) == 5
    assert http.calls == []

    # Asking for one more session fetches exactly that date.
    new_day = pd.Timestamp(SESSIONS[-6])
    url = bh.BHAVCOPY_URL.format(ddmmyyyy=new_day.strftime("%d%m%Y"))
    row = f"AAA, EQ, {new_day.strftime('%d-%b-%Y')}, 100, 100, 101, 99, 100.5, 100.5, 100.5, 1000, 1.0, 10, 500, 50"
    http = FakeHttp({url: FakeResponse(200, _bhavcopy_text(row))})
    result = bh.sync_bhavcopy(
        store, calendar, SESSIONS[-1], lookback_sessions=6, sleep_seconds=0, http=http
    )
    assert result.fetched_dates == [str(new_day.date())]
    assert len(result.skipped_existing) == 5
    assert http.calls == [url]

    after = store.read("bhavcopy_bars")
    assert len(after) == len(before) + 1
    assert (after["date"] == new_day).sum() == 1
    raw_file = (
        tmp_path
        / "raw"
        / "bhavcopy"
        / f"sec_bhavdata_full_{new_day.strftime('%d%m%Y')}.csv"
    )
    assert raw_file.exists()


# ---------------------------------------------------------------------- yfinance


def _ticker_frame(dates, closes, divs=None, splits=None) -> pd.DataFrame:
    closes = np.asarray(closes, dtype="float64")
    n = len(closes)
    return pd.DataFrame(
        {
            "Open": closes * 0.99,
            "High": closes * 1.01,
            "Low": closes * 0.98,
            "Close": closes,
            "Adj Close": closes * 0.95,
            "Volume": np.full(n, 1000.0),
            "Dividends": np.zeros(n)
            if divs is None
            else np.asarray(divs, dtype="float64"),
            "Stock Splits": np.zeros(n)
            if splits is None
            else np.asarray(splits, dtype="float64"),
        },
        index=pd.DatetimeIndex(dates),
    )


@pytest.fixture()
def yf_frame() -> pd.DataFrame:
    dates = ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]
    rel = _ticker_frame(
        dates, [100, 101, 102, 103], divs=[0, 0, 2.5, 0], splits=[0, 0, 0, 2.0]
    )
    infy = _ticker_frame(dates, [500, 501, 502, 503])
    return pd.concat({"RELIANCE.NS": rel, "INFY.NS": infy}, axis=1)


def test_parse_download_frame_multiindex(yf_frame):
    parsed = yfs.parse_download_frame(yf_frame, "RELIANCE.NS")
    assert parsed is not None
    bars, actions = parsed
    assert list(bars.columns) == [
        "date",
        "open",
        "high",
        "low",
        "close",
        "adj_close",
        "volume",
    ]
    assert len(bars) == 4
    assert list(bars["date"]) == list(
        pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]).astype(
            "datetime64[ns]"
        )
    )
    assert bars["close"].iloc[0] == pytest.approx(100.0)
    assert bars["adj_close"].iloc[0] == pytest.approx(95.0)
    assert bars["open"].iloc[0] == pytest.approx(99.0)
    assert bars["volume"].iloc[0] == pytest.approx(1000.0)

    assert list(actions.columns) == ["ex_date", "type", "value"]
    assert len(actions) == 2
    div = actions.loc[actions["type"] == "dividend"].iloc[0]
    assert div["ex_date"] == pd.Timestamp("2024-01-03")
    assert div["value"] == pytest.approx(2.5)
    split = actions.loc[actions["type"] == "split"].iloc[0]
    assert split["ex_date"] == pd.Timestamp("2024-01-04")
    assert split["value"] == pytest.approx(2.0)


def test_parse_download_frame_end_filter_and_flat_columns(yf_frame):
    rel_flat = yf_frame["RELIANCE.NS"]
    bars, actions = yfs.parse_download_frame(rel_flat, "RELIANCE.NS")
    assert len(bars) == 4 and len(actions) == 2

    bars, actions = yfs.parse_download_frame(
        yf_frame, "RELIANCE.NS", end=date(2024, 1, 2)
    )
    assert len(bars) == 2
    assert actions.empty
    assert list(actions.columns) == ["ex_date", "type", "value"]


def test_parse_download_frame_edge_cases(yf_frame):
    assert yfs.parse_download_frame(yf_frame, "UNKNOWN.NS") is None
    assert yfs.parse_download_frame(pd.DataFrame(), "RELIANCE.NS") is None

    broken = yf_frame.copy()
    broken.loc[pd.Timestamp("2024-01-02"), ("RELIANCE.NS", "Close")] = np.nan
    bars, _ = yfs.parse_download_frame(broken, "RELIANCE.NS")
    assert len(bars) == 3
    assert pd.Timestamp("2024-01-02") not in set(bars["date"])


def test_latest_complete_session_cutoff():
    tz = yfs.IST
    assert yfs.latest_complete_session_cutoff(
        datetime(2026, 12, 24, 15, 0, tzinfo=tz)
    ) == date(2026, 12, 23)
    assert yfs.latest_complete_session_cutoff(
        datetime(2026, 12, 24, 16, 0, tzinfo=tz)
    ) == date(2026, 12, 24)
    assert yfs.latest_complete_session_cutoff(
        datetime(2026, 12, 24, 20, 0, tzinfo=tz)
    ) == date(2026, 12, 24)
    # Naive datetimes are interpreted as IST.
    assert yfs.latest_complete_session_cutoff(datetime(2026, 12, 24, 15, 59)) == date(
        2026, 12, 23
    )


# ---------------------------------------------------------------------- NSE index archive


def test_parse_index_snapshot_new_and_old_formats():
    new_text = (
        "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,"
        "Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\n"
        "Nifty 50,24-12-2026,25490.45,25496.25,25253,25280.4,-245.6,-.96,201792784,19347.86,20.59,3.1,1.35\n"
        "Nifty 500,24-12-2026,23800,23850,23700,23664.05,-100,-.4,23225900,20000,22,3,1.2\n"
    )
    parsed = ni.parse_index_snapshot_csv(new_text, day=date(2026, 12, 24))
    assert list(parsed["index_name"]) == ["Nifty 50", "Nifty 500"]
    row = parsed.iloc[0]
    assert row["date"] == pd.Timestamp("2026-12-24")
    assert row["close"] == pytest.approx(25280.4)
    assert row["open"] == pytest.approx(25490.45)
    assert row["volume"] == pytest.approx(201792784)

    old_text = (
        "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,"
        "Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield\n"
        "CNX Nifty,15/04/2015,8844.75,8844.8,8722.4,8750.2,-83.8,-0.95,170458015,8908.26,23.43,3.77,1.25\n"
        "CNX 500,15/04/2015,11000,11010,10850,10875.5,-50,-0.45,1200000,5000,20,3,1.1\n"
    )
    old = ni.parse_index_snapshot_csv(old_text, day=date(2015, 4, 15))
    assert list(old["index_name"]) == ["CNX Nifty", "CNX 500"]
    assert old["date"].iloc[0] == pd.Timestamp("2015-04-15")
    assert old["close"].iloc[0] == pytest.approx(8750.2)

    # Stale-file guard: rows whose own date differs from the request are dropped.
    assert ni.parse_index_snapshot_csv(old_text, day=date(2015, 4, 16)).empty

    with pytest.raises(ni.IndexArchiveError):
        ni.parse_index_snapshot_csv("bad,header\n1,2\n")


def _snapshot_text(rows: list[tuple[str, str, float]]) -> str:
    lines = [
        (
            "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,"
            "Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield"
        )
    ]
    for name, day_str, close in rows:
        lines.append(
            f"{name},{day_str},{close - 10},{close + 10},{close - 20},{close},5,0.1,1000,10,20,3,1.2"
        )
    return "\n".join(lines) + "\n"


def test_fill_index_gaps_adds_missing_session_from_official_archive():
    sessions = pd.bdate_range("2024-01-01", periods=4)
    calendar = TradingCalendar.from_sessions(sessions)
    n50 = make_index_bars("NIFTY50", sessions[[0, 1, 3]], start=20000.0)
    n500 = make_index_bars("NIFTY500", sessions, start=18000.0)
    index_bars = pd.concat([n50, n500], ignore_index=True)

    missing_day = pd.Timestamp(sessions[2])
    url = ni.INDEX_CLOSE_ALL_URL.format(ddmmyyyy=missing_day.strftime("%d%m%Y"))
    text = _snapshot_text(
        [
            ("Nifty 50", missing_day.strftime("%d-%m-%Y"), 21750.0),
            ("Nifty 500", missing_day.strftime("%d-%m-%Y"), 19500.0),
        ]
    )
    http = FakeHttp({url: FakeResponse(200, text)})
    filled, result = ni.fill_index_gaps(
        index_bars, calendar, http=http, sleep_seconds=0
    )

    assert result.filled == {"NIFTY50": [str(missing_day.date())]}
    assert result.unavailable == {}
    n50_rows = filled.loc[filled["index"] == "NIFTY50"].sort_values("date")
    assert len(n50_rows) == 4
    new_row = n50_rows.loc[n50_rows["date"] == missing_day].iloc[0]
    assert new_row["close"] == pytest.approx(21750.0)
    assert new_row["source"] == "nse_ind_close_all"
    # No duplicates and NIFTY500 untouched.
    assert not filled.duplicated(subset=["index", "date"]).any()
    assert len(filled.loc[filled["index"] == "NIFTY500"]) == 4


def test_fill_index_gaps_marks_stale_or_missing_archive_as_unavailable():
    sessions = pd.bdate_range("2024-01-01", periods=4)
    calendar = TradingCalendar.from_sessions(sessions)
    n50 = make_index_bars("NIFTY50", sessions[[0, 1, 3]], start=20000.0)
    index_bars = pd.concat(
        [n50, make_index_bars("NIFTY500", sessions, start=18000.0)], ignore_index=True
    )

    missing_day = pd.Timestamp(sessions[2])
    url = ni.INDEX_CLOSE_ALL_URL.format(ddmmyyyy=missing_day.strftime("%d%m%Y"))
    # Archive serves the previous day's snapshot (stale date) -> must be rejected.
    stale = _snapshot_text([("Nifty 50", "02-01-2024", 20000.0)])
    http = FakeHttp({url: FakeResponse(200, stale)})
    filled, result = ni.fill_index_gaps(
        index_bars, calendar, http=http, sleep_seconds=0
    )
    assert result.filled == {}
    assert result.unavailable == {"NIFTY50": [str(missing_day.date())]}
    assert len(filled) == len(index_bars)

    # 404 from the archive -> unavailable, nothing added.
    filled2, result2 = ni.fill_index_gaps(
        index_bars, calendar, http=FakeHttp({}), sleep_seconds=0
    )
    assert result2.unavailable == {"NIFTY50": [str(missing_day.date())]}
    assert len(filled2) == len(index_bars)


def test_wrong_session_bhavcopy_is_never_cached(tmp_path):
    day = SESSIONS[-1]
    url = bh.BHAVCOPY_URL.format(ddmmyyyy=day.strftime("%d%m%Y"))
    http = FakeHttp({url: FakeResponse(200, FIXTURE.read_text(encoding="utf-8"))})
    with pytest.raises(bh.BhavcopyError):
        bh.fetch_bhavcopy(day.date(), http=http)
    from quant.data.store import ParquetStore

    store = ParquetStore(tmp_path)
    result = bh.sync_bhavcopy(
        store, TradingCalendar.from_sessions([day]), day, 1, http=http
    )
    assert result.failed_dates == [str(day.date())]
    assert not store.exists("bhavcopy_bars")
