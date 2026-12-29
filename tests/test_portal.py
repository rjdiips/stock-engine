from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from builders import SESSIONS, build_clean_store, build_dividend_store

from quant.data.portal import DataPortal


@pytest.fixture()
def store(tmp_path):
    return build_clean_store(tmp_path)


def test_as_of_caps_bars_panels_and_indices(store):
    as_of = pd.Timestamp(SESSIONS[14])
    portal = DataPortal(store, as_of=as_of)

    bars = portal.bars()
    assert bars["date"].max() == as_of
    assert bars["date"].min() == pd.Timestamp(SESSIONS[0])
    assert len(bars) == 2 * 15  # AAA and BBB for 15 sessions

    panel = portal.close_panel()
    assert panel.index.max() == as_of
    assert list(panel.columns) == ["AAA", "BBB"]
    assert len(panel) == 15

    idx = portal.index_bars()
    assert idx["date"].max() == as_of
    idx_panel = portal.index_close_panel()
    assert list(idx_panel.columns) == ["NIFTY50", "NIFTY500"]

    assert portal.calendar().last == as_of
    assert portal.latest_bar_date() == as_of


def test_as_of_is_inclusive_and_handles_non_session_dates(store):
    friday = pd.Timestamp(SESSIONS[4])
    saturday = friday + pd.Timedelta(days=1)
    portal = DataPortal(store, as_of=saturday)
    assert portal.bars()["date"].max() == friday
    assert len(portal.bars(["AAA"])) == 5


def test_symbol_start_end_filters_and_unknown_symbol(store):
    portal = DataPortal(store, as_of=SESSIONS[14])
    start, end = pd.Timestamp(SESSIONS[3]), pd.Timestamp(SESSIONS[6])
    bars = portal.bars(["AAA"], start=start, end=end)
    assert list(bars["date"]) == list(SESSIONS[3:7])
    assert set(bars["symbol"]) == {"AAA"}

    # End beyond as_of is clamped to as_of.
    bars = portal.bars("BBB", start=SESSIONS[12], end=SESSIONS[20])
    assert list(bars["date"]) == list(SESSIONS[12:15])

    empty = portal.bars(["NOT_A_SYMBOL"])
    assert empty.empty
    assert list(empty.columns)[:3] == ["symbol", "date", "open"]
    empty_panel = portal.close_panel(["NOT_A_SYMBOL"])
    assert empty_panel.empty
    assert empty_panel.index.name == "date"


def test_window_start_after_as_of_returns_nothing(store):
    portal = DataPortal(store, as_of=SESSIONS[5])
    assert portal.bars(start=SESSIONS[10]).empty
    assert portal.index_bars(start=SESSIONS[10]).empty


def test_adjusted_view_scales_ohlc_and_preserves_volume(tmp_path):
    store, ex, dividend = build_dividend_store(tmp_path)
    portal = DataPortal(store, as_of=SESSIONS[-1])

    raw = portal.bars(["AAA"], adjusted=False).set_index("date")
    adj = portal.bars(["AAA"], adjusted=True).set_index("date")
    for col in ("open", "high", "low", "close"):
        factor = 1 - dividend / raw.loc[SESSIONS[9], "close"]
        assert np.allclose(adj[col], raw[col] * np.where(raw.index < ex, factor, 1))
    assert np.allclose(adj["volume"], raw["volume"])

    raw_panel = portal.close_panel(["AAA"], adjusted=False)
    adj_panel = portal.close_panel(["AAA"], adjusted=True)
    assert np.allclose(adj_panel["AAA"], adj["close"])
    assert np.allclose(raw_panel["AAA"], raw["close"])


def test_corporate_actions_are_capped_by_as_of(tmp_path):
    store, ex_date, _dividend = build_dividend_store(tmp_path)
    before = DataPortal(store, as_of=ex_date - pd.Timedelta(days=1))
    on_day = DataPortal(store, as_of=ex_date)
    assert before.corporate_actions().empty
    actions = on_day.corporate_actions(symbols="AAA")
    assert len(actions) == 1
    assert actions["ex_date"].iloc[0] == ex_date
    assert actions["type"].iloc[0] == "dividend"


def test_bhavcopy_bars_and_instruments_are_filtered(store):
    portal = DataPortal(store, as_of=SESSIONS[-3])
    bhav = portal.bhavcopy_bars()
    assert not bhav.empty
    assert bhav["date"].max() == pd.Timestamp(SESSIONS[-3])
    assert set(bhav["symbol"]) == {"AAA", "BBB"}
    filtered = portal.bhavcopy_bars("AAA", series="EQ")
    assert set(filtered["symbol"]) == {"AAA"}
    assert portal.bhavcopy_bars(series="BE").empty

    with pytest.raises(PermissionError):
        portal.instruments()
    instruments = DataPortal(store).instruments()
    assert list(instruments["symbol"]) == ["AAA", "BBB"]


def test_with_as_of_creates_new_portal(store):
    full = DataPortal(store)
    capped = full.with_as_of(SESSIONS[9])
    assert full.as_of is None
    assert capped.as_of == pd.Timestamp(SESSIONS[9])
    assert len(capped.bars()) == 2 * 10
    assert len(full.bars()) == 2 * len(SESSIONS)


def test_future_mutation_does_not_change_past_results(store):
    cutoff = pd.Timestamp(SESSIONS[14])
    before = DataPortal(store, as_of=cutoff)
    bars_before = before.bars().reset_index(drop=True)
    panel_before = before.close_panel()
    index_before = before.index_bars().reset_index(drop=True)

    # Rewrite the future: prices after the cutoff double.
    bars = store.read("bars").copy()
    future = bars["date"] > cutoff
    for col in ("open", "high", "low", "close", "adj_close"):
        bars.loc[future, col] *= 2.0
    store.write("bars", bars)
    index_bars = store.read("index_bars").copy()
    idx_future = index_bars["date"] > cutoff
    for col in ("open", "high", "low", "close"):
        index_bars.loc[idx_future, col] *= 3.0
    store.write("index_bars", index_bars)

    after = DataPortal(store, as_of=cutoff)
    pd.testing.assert_frame_equal(before.bars().reset_index(drop=True), bars_before)
    pd.testing.assert_frame_equal(before.close_panel(), panel_before)
    pd.testing.assert_frame_equal(after.bars().reset_index(drop=True), bars_before)
    pd.testing.assert_frame_equal(after.close_panel(), panel_before)
    pd.testing.assert_frame_equal(
        after.index_bars().reset_index(drop=True), index_before
    )

    # The uncapped portal does see the changed future.
    full_after = DataPortal(store).bars()
    assert (
        full_after.loc[full_after["date"] == SESSIONS[-1], "close"].max()
        > bars_before["close"].max()
    )


def test_summary_reflects_store_contents(store):
    info = DataPortal(store).summary()
    assert info["n_symbols"] == 2
    assert info["n_bars"] == 2 * len(SESSIONS)
    assert info["bhavcopy_sessions"] == 5
    assert info["indices"] == ["NIFTY50", "NIFTY500"]
    assert info["first_bar_date"] == str(SESSIONS[0].date())
    assert info["last_bar_date"] == str(SESSIONS[-1].date())


def test_restricted_portal(store):
    portal = DataPortal(store, SESSIONS[4])
    assert not hasattr(portal, "store")
    for later in (SESSIONS[5], None, pd.NaT):
        with pytest.raises(ValueError):
            portal.with_as_of(later)
    assert portal.with_as_of(SESSIONS[2]).latest_bar_date() == SESSIONS[2]
    assert portal.summary()["n_bars"] == 10
    assert portal.summary()["last_bar_date"] == "2024-01-05"
    assert portal.summary()["bhavcopy_sessions"] == 0


def test_future_dividend_does_not_rescale_visible_prices(tmp_path):
    store, ex, _ = build_dividend_store(tmp_path)
    portal = DataPortal(store, SESSIONS[9])
    raw = portal.bars("AAA")
    assert np.allclose(raw.adj_close, raw.close)
    assert np.allclose(portal.close_panel("AAA").AAA, raw.close)
    assert portal.summary()["n_actions"] == 0
    assert np.allclose(
        DataPortal(store, ex).bars("AAA", end=SESSIONS[9]).adj_close, raw.close
    )


def test_split_units_and_dividend_cash(tmp_path):
    store, _, _ = build_dividend_store(tmp_path)
    actions = store.read("corporate_actions").copy()
    actions.loc[1] = ["AAA", SESSIONS[15], "split", 2.0, "test"]
    store.write("corporate_actions", actions)
    bars = store.read("bars").copy()
    bars.loc[bars.symbol == "AAA", "close"] = 500.0
    store.write("bars", bars)
    before = DataPortal(store, SESSIONS[14])
    after = DataPortal(store, SESSIONS[15])
    assert before.corporate_actions().value.tolist() == [4.0]
    assert before.bars("AAA").iloc[-1].volume == 507
    assert before.close_panel("AAA").iloc[-1, 0] == 1000
    raw = after.bars("AAA").tail(2)
    assert raw.close.tolist() == [1000, 500]
    assert raw.iloc[0].close * 10 == raw.iloc[1].close * 20
    assert after.close_panel("AAA").AAA.tail(2).tolist() == [500, 500]
    assert after.bars("AAA", adjusted=True).iloc[-2].volume == 1014
