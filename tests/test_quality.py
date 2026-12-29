from __future__ import annotations

import pandas as pd
import pytest
from builders import SESSIONS, build_clean_store, build_dividend_store, make_bars

from quant.data.quality import load_reviewed_events, run_quality_checks
from quant.data.store import ParquetStore

ALL_CHECKS = {
    "tables_present",
    "duplicates",
    "ohlc_sanity",
    "adjustment_consistency",
    "large_moves",
    "calendar_alignment",
    "coverage",
    "session_participation",
    "index_coverage",
    "cross_source_bhavcopy",
}


def _statuses(report) -> dict[str, str]:
    return {c.name: c.status for c in report.checks}


def test_clean_store_passes_every_check(tmp_path):
    store = build_clean_store(tmp_path)
    report = run_quality_checks(store)

    assert {c.name for c in report.checks} == ALL_CHECKS
    assert report.get("large_moves").status == "pass"  # no moves at all
    assert _statuses(report) == {name: "pass" for name in ALL_CHECKS}
    assert report.status == "pass"
    assert report.counts() == {"pass": len(ALL_CHECKS), "warn": 0, "fail": 0}

    markdown = report.to_markdown()
    assert "# Data quality report" in markdown
    assert "**Overall status:** **PASS**" in markdown
    assert "`cross_source_bhavcopy`" in markdown
    assert "_... " not in markdown  # coverage has only 2 symbols

    payload = report.to_json_dict()
    assert payload["status"] == "pass"
    assert len(payload["checks"]) == len(ALL_CHECKS)


def test_missing_required_tables_fail(tmp_path):
    store = ParquetStore(tmp_path)
    store.write("bars", make_bars("AAA"))
    report = run_quality_checks(store)
    assert report.status == "fail"
    assert report.checks[0].name == "tables_present"
    assert report.checks[0].status == "fail"
    assert "index_bars" in report.checks[0].summary


def test_duplicate_rows_and_impossible_ohlc_fail(tmp_path):
    store = build_clean_store(tmp_path)
    bars = store.read("bars").copy()
    bars.loc[1, "low"] = bars.loc[1, "high"] * 1.5  # low above high
    bars = pd.concat([bars, bars.iloc[[0]]], ignore_index=True)
    store.write("bars", bars)

    report = run_quality_checks(store)
    assert report.get("duplicates").status == "fail"
    assert report.get("ohlc_sanity").status == "fail"
    assert report.status == "fail"
    assert "low above open/close" in report.get("ohlc_sanity").details["reasons"].iloc[
        0
    ] or ("high below low" in report.get("ohlc_sanity").details["reasons"].iloc[0])


def test_dividend_consistent_with_adjustment_passes(tmp_path):
    store, _, _ = build_dividend_store(tmp_path)
    report = run_quality_checks(store)
    check = report.get("adjustment_consistency")
    assert check.status == "pass", check.summary
    assert "1 dividend(s) reconciled (0 mismatch)" in check.summary
    assert report.status == "pass"


def test_dividend_without_matching_adjustment_warns(tmp_path):
    store, _, _ = build_dividend_store(tmp_path)
    # Record a second, unexplained dividend: the factor never jumps for it.
    actions = store.read("corporate_actions").copy()
    extra = pd.DataFrame(
        {
            "symbol": ["BBB"],
            "ex_date": [pd.Timestamp(SESSIONS[12])],
            "type": ["dividend"],
            "value": [3.0],
            "source": ["test"],
        }
    )
    store.write("corporate_actions", pd.concat([actions, extra], ignore_index=True))
    report = run_quality_checks(store)
    check = report.get("adjustment_consistency")
    assert check.status == "warn"
    assert "1 mismatch" in check.summary
    assert "dividend_mismatch" in set(check.details["issue"])


def test_unexplained_factor_jump_warns(tmp_path):
    store = build_clean_store(tmp_path)
    bars = store.read("bars").copy()
    mask = (bars["symbol"] == "AAA") & (bars["date"] >= pd.Timestamp(SESSIONS[10]))
    bars.loc[mask, "adj_close"] = bars.loc[mask, "adj_close"] * 0.97
    store.write("bars", bars)
    report = run_quality_checks(store)
    check = report.get("adjustment_consistency")
    assert check.status == "warn"
    assert "1 unexplained factor jump(s)" in check.summary
    assert "unexplained_factor_jump" in set(check.details["issue"])


def test_bad_adjustment_factor_fails(tmp_path):
    store = build_clean_store(tmp_path)
    bars = store.read("bars").copy()
    bars.loc[3, "adj_close"] = bars.loc[3, "close"] * 1.5  # factor > 1 is impossible
    store.write("bars", bars)
    report = run_quality_checks(store)
    assert report.get("adjustment_consistency").status == "fail"


def test_large_moves_warn_until_reviewed(tmp_path):
    store = build_clean_store(tmp_path)
    bars = store.read("bars").copy()
    mask = (bars["symbol"] == "AAA") & (bars["date"] >= pd.Timestamp(SESSIONS[10]))
    for col in ("open", "high", "low", "close", "adj_close"):
        bars.loc[mask, col] = bars.loc[mask, col] * 2.0
    store.write("bars", bars)

    report = run_quality_checks(store)
    check = report.get("large_moves")
    assert check.status == "warn"
    assert "unreviewed" in check.summary
    assert "AAA" in check.summary
    assert len(check.details) == 1
    # Doubling on day 10 after a 0.2% daily uptrend = 2 * 1.002 - 1 = +100.4%.
    assert check.details["return_pct"].iloc[0] == pytest.approx(100.4, rel=1e-3)
    assert check.details["review"].iloc[0] == "UNREVIEWED"

    reviewed = pd.DataFrame(
        {
            "symbol": ["AAA"],
            "date": [pd.Timestamp(SESSIONS[10])],
            "kind": ["test_event"],
            "note": ["verified"],
        }
    )
    reviewed["date"] = reviewed["date"].astype("datetime64[ns]")
    report = run_quality_checks(store, reviewed_events=reviewed)
    check = report.get("large_moves")
    assert check.status == "pass"
    assert "all explained by reviewed corporate events" in check.summary
    assert check.details["review"].iloc[0].startswith("test_event: verified")


def test_bars_on_non_session_dates_warn(tmp_path):
    store = build_clean_store(tmp_path)
    bars = store.read("bars").copy()
    extra = bars.loc[bars["symbol"] == "AAA"].iloc[[-1]].copy()
    extra["date"] = pd.Timestamp(SESSIONS[-1]) + pd.Timedelta(days=1)  # Saturday
    store.write("bars", pd.concat([bars, extra], ignore_index=True))
    report = run_quality_checks(store)
    check = report.get("calendar_alignment")
    assert check.status == "warn"
    assert "non-session" in check.summary
    assert set(check.details["table"]) == {"bars"}


def test_missing_symbol_day_is_caught_by_coverage_and_participation(tmp_path):
    store = build_clean_store(tmp_path)
    bars = store.read("bars").copy()
    mask = (bars["symbol"] == "AAA") & (bars["date"] == pd.Timestamp(SESSIONS[5]))
    store.write("bars", bars.loc[~mask])
    report = run_quality_checks(store)
    # One missing day out of 30 is < 2%, so coverage still passes but shows it...
    coverage = report.get("coverage")
    aaa = coverage.details.set_index("symbol").loc["AAA"]
    assert aaa["missing_sessions"] == 1
    # ...while participation notices that only half the active symbols traded.
    check = report.get("session_participation")
    assert check.status == "warn"
    assert check.details["symbols_with_bars"].iloc[0] == 1
    assert check.details["ratio"].iloc[0] == pytest.approx(0.5)


def test_missing_index_session_warns_including_early_gap(tmp_path):
    store = build_clean_store(tmp_path)
    idx = store.read("index_bars").copy()
    # Drop the first session of NIFTY50: an early gap must not be hidden.
    mask = (idx["index"] == "NIFTY50") & (idx["date"] == pd.Timestamp(SESSIONS[0]))
    store.write("index_bars", idx.loc[~mask])
    report = run_quality_checks(store)
    check = report.get("index_coverage")
    assert check.status == "warn"
    assert "NIFTY50: 1 missing session(s)" in check.summary


def test_cross_source_detects_close_mismatch(tmp_path):
    store = build_clean_store(tmp_path)
    bhav = store.read("bhavcopy_bars").copy()
    bhav.loc[bhav.index[0], "close"] = bhav.loc[bhav.index[0], "close"] * 1.02
    store.write("bhavcopy_bars", bhav)
    report = run_quality_checks(store)
    check = report.get("cross_source_bhavcopy")
    assert check.status == "warn"
    assert "close mismatches >0.50%: 1" in check.summary


def test_cross_source_warns_when_bhavcopy_absent(tmp_path):
    store = build_clean_store(tmp_path)
    (tmp_path / "processed" / "bhavcopy_bars.parquet").unlink()
    store.clear_cache()
    report = run_quality_checks(store)
    assert report.get("tables_present").status == "warn"
    assert report.get("cross_source_bhavcopy").status == "warn"
    assert "skipped" in report.get("cross_source_bhavcopy").summary


def test_load_reviewed_events(tmp_path):
    path = tmp_path / "events.toml"
    path.write_text(
        '[[large_moves]]\nsymbol = "aaa"\ndate = "2024-01-05"\nkind = "split"\nnote = "checked"\n',
        encoding="utf-8",
    )
    events = load_reviewed_events(path)
    assert list(events.columns) == ["symbol", "date", "kind", "note"]
    assert events["symbol"].iloc[0] == "AAA"
    assert events["date"].iloc[0] == pd.Timestamp("2024-01-05")
    assert events["date"].dtype == "datetime64[ns]"
    assert events["kind"].iloc[0] == "split"

    assert load_reviewed_events(tmp_path / "missing.toml").empty
    empty_file = tmp_path / "empty.toml"
    empty_file.write_text("# nothing here\n", encoding="utf-8")
    assert load_reviewed_events(empty_file).empty

    bad = tmp_path / "bad.toml"
    bad.write_text('[[large_moves]]\nsymbol = "AAA"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_reviewed_events(bad)


def test_missing_entire_symbol_fails(tmp_path):
    store = build_clean_store(tmp_path)
    store.write("bars", store.read("bars").query("symbol != 'BBB'"))
    report = run_quality_checks(store)
    assert report.get("coverage").status == "fail"
    assert "BBB" in report.get("coverage").summary
    assert report.get("cross_source_bhavcopy").status == "fail"


@pytest.mark.parametrize("table", ["bars", "bhavcopy_bars"])
def test_unmatched_symbol_date_fails(tmp_path, table):
    store = build_clean_store(tmp_path)
    store.write(table, store.read(table).iloc[:-1])
    check = run_quality_checks(store).get("cross_source_bhavcopy")
    assert check.status == "fail"
    assert "BBB" in check.summary


def test_missing_requested_bhavcopy_session_fails(tmp_path):
    store = build_clean_store(tmp_path)
    store.raw_dir.mkdir(exist_ok=True)
    (store.raw_dir / "sync_manifest.json").write_text('{"bhavcopy_requested": 5}')
    bhav = store.read("bhavcopy_bars")
    store.write("bhavcopy_bars", bhav[bhav.date != SESSIONS[-3]])
    assert run_quality_checks(store).get("cross_source_bhavcopy").status == "fail"


def test_missing_configured_index_fails(tmp_path):
    store = build_clean_store(tmp_path)
    store.raw_dir.mkdir(exist_ok=True)
    (store.raw_dir / "sync_manifest.json").write_text(
        '{"config":{"indices":{"NIFTY50":"a","NIFTY500":"b"}}}'
    )
    idx = store.read("index_bars")
    store.write("index_bars", idx[idx["index"] == "NIFTY50"])
    assert run_quality_checks(store).get("index_coverage").status == "fail"


def test_missing_actions_table_blocks_execution(tmp_path):
    store = build_clean_store(tmp_path)
    store.table_path("corporate_actions").unlink()
    assert run_quality_checks(store).status == "fail"


def test_missing_split_from_snapshot_fails(tmp_path):
    store = build_clean_store(tmp_path)
    store.raw_dir.mkdir(exist_ok=True)
    (store.raw_dir / "sync_manifest.json").write_text('{"n_splits": 1}')
    assert run_quality_checks(store).get("adjustment_consistency").status == "fail"
