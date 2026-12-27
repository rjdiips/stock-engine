from __future__ import annotations

from dataclasses import fields

from builders import build_clean_store
from quant.cli import main
from quant.data.sync import SyncSummary


def test_info_command_prints_store_summary(tmp_path, capsys):
    build_clean_store(tmp_path)
    code = main(["data", "info", "--data-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "Stocks         : 2 symbols" in out
    assert "Index NIFTY50" in out
    assert "Index NIFTY500" in out


def test_info_command_without_data_returns_error(tmp_path, capsys):
    code = main(["data", "info", "--data-dir", str(tmp_path)])
    assert code == 1
    assert "No data found" in capsys.readouterr().err


def test_check_command_writes_report_and_passes_on_clean_store(tmp_path, capsys):
    build_clean_store(tmp_path)
    report = tmp_path / "quality.md"
    events = tmp_path / "no_events.toml"

    code = main(
        [
            "data",
            "check",
            "--data-dir",
            str(tmp_path),
            "--report",
            str(report),
            "--events",
            str(events),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "Overall: PASS" in out
    assert "[PASS]" in out
    assert report.exists()
    assert "**Overall status:** **PASS**" in report.read_text(encoding="utf-8")


def test_check_command_fails_on_empty_data_dir(tmp_path, capsys):
    report = tmp_path / "quality.md"
    code = main(
        [
            "data",
            "check",
            "--data-dir",
            str(tmp_path),
            "--report",
            str(report),
            "--events",
            str(tmp_path / "none.toml"),
        ]
    )
    out = capsys.readouterr().out
    assert code == 1
    assert "Overall: FAIL" in out
    assert "tables_present" in out
    assert report.exists()


def test_sync_summary_exposes_data_quality_fields():
    """Lock the sync manifest contract: these keys must keep existing for auditability."""

    names = {f.name for f in fields(SyncSummary)}
    expected = {
        "effective_end",
        "calendar_sessions",
        "calendar_min_votes",
        "excluded_candidate_dates",
        "dropped_non_session_bars",
        "index_gaps_filled",
        "index_gaps_unavailable",
        "bhavcopy_fetched",
        "bhavcopy_failed",
        "checksums",
        "universe_survivorship_bias",
    }
    assert expected <= names


def test_parser_rejects_unknown_command():
    try:
        main(["data", "nonsense"])
    except SystemExit as exc:
        assert exc.code == 2
    else:  # pragma: no cover
        raise AssertionError("expected SystemExit")
