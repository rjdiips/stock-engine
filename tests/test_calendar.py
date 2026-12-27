from __future__ import annotations

import pandas as pd
import pytest

from quant.data.calendar import TradingCalendar, session_votes


def test_navigation_and_membership():
    cal = TradingCalendar.from_sessions(
        pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-05"])
    )
    assert len(cal) == 3
    assert cal.first == pd.Timestamp("2024-01-01")
    assert cal.last == pd.Timestamp("2024-01-05")

    assert cal.is_session("2024-01-03")
    assert cal.is_session("2024-01-03 15:30:00")  # time part is ignored
    assert not cal.is_session("2024-01-04")
    assert "2024-01-05" in cal
    assert "2024-01-04" not in cal

    assert cal.next_session("2024-01-01") == pd.Timestamp("2024-01-03")
    assert cal.prev_session("2024-01-05") == pd.Timestamp("2024-01-03")
    assert cal.on_or_before("2024-01-04") == pd.Timestamp("2024-01-03")
    assert cal.on_or_before("2024-01-05") == pd.Timestamp("2024-01-05")
    assert cal.on_or_after("2024-01-02") == pd.Timestamp("2024-01-03")
    assert cal.on_or_after("2024-01-03") == pd.Timestamp("2024-01-03")

    assert list(cal.between("2024-01-01", "2024-01-03")) == [
        pd.Timestamp("2024-01-01"),
        pd.Timestamp("2024-01-03"),
    ]
    assert list(cal.between(start="2024-01-02")) == [
        pd.Timestamp("2024-01-03"),
        pd.Timestamp("2024-01-05"),
    ]
    assert list(cal.between(end="2024-01-02")) == [pd.Timestamp("2024-01-01")]

    with pytest.raises(IndexError):
        cal.next_session("2024-01-05")
    with pytest.raises(IndexError):
        cal.prev_session("2024-01-01")
    with pytest.raises(IndexError):
        cal.on_or_before("2023-12-31")


def test_constructor_normalizes_sorts_and_deduplicates():
    cal = TradingCalendar.from_sessions(
        pd.to_datetime(
            [
                "2024-01-05 15:30",
                "2024-01-01 09:15",
                "2024-01-05 09:15",
                "2024-01-03 09:15",
            ]
        )
    )
    assert list(cal.sessions) == list(
        pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-05"]).astype(
            "datetime64[ns]"
        )
    )
    assert cal.sessions.dtype == "datetime64[ns]"


def test_from_index_bars_uses_requested_index():
    frame = pd.DataFrame(
        {
            "index": ["NIFTY50", "NIFTY50", "NIFTY500"],
            "date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-01"]),
        }
    )
    cal = TradingCalendar.from_index_bars(frame, index="NIFTY50")
    assert list(cal.sessions) == list(
        pd.to_datetime(["2024-01-01", "2024-01-02"]).astype("datetime64[ns]")
    )
    with pytest.raises(ValueError):
        TradingCalendar.from_index_bars(frame, index="MISSING")


def test_session_votes_counts_each_source_once_per_date():
    votes = session_votes(
        {
            "a": [
                "2024-01-01",
                "2024-01-01",
                "2024-01-02",
            ],  # duplicate date counts once
            "b": ["2024-01-02", "2024-01-03"],
            "c": ["2024-01-03"],
        }
    )
    assert votes[pd.Timestamp("2024-01-01")] == 1
    assert votes[pd.Timestamp("2024-01-02")] == 2
    assert votes[pd.Timestamp("2024-01-03")] == 2


def test_from_sources_majority_vote_drops_single_source_dates():
    sources = {
        "NIFTY50": ["2024-01-01", "2024-01-02", "2024-01-03"],
        "NIFTY500": ["2024-01-01", "2024-01-03"],
        "stocks": [
            "2024-01-01",
            "2024-01-02",
            "2024-01-03",
            "2024-01-04",
        ],  # 01-04 phantom
    }
    cal = TradingCalendar.from_sources(sources, min_votes=2)
    assert list(cal.sessions) == list(
        pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]).astype(
            "datetime64[ns]"
        )
    )
    # with min_votes=3 only dates all three agree on survive
    cal3 = TradingCalendar.from_sources(sources, min_votes=3)
    assert list(cal3.sessions) == list(
        pd.to_datetime(["2024-01-01", "2024-01-03"]).astype("datetime64[ns]")
    )
    with pytest.raises(ValueError):
        TradingCalendar.from_sources(sources, min_votes=0)


def test_to_frame_roundtrip():
    cal = TradingCalendar.from_sessions(pd.to_datetime(["2024-01-01", "2024-01-02"]))
    frame = cal.to_frame()
    assert list(frame.columns) == ["date"]
    assert list(frame["date"]) == list(cal.sessions)
