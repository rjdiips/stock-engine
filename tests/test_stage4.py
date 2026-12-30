import json

import pandas as pd
import pytest

from quant.stage4 import reserve_and_publish, run
from quant.stage4.audit import check_prefix, read_levels
from quant.stage4.score import scored_paths, verdict


def test_sealed_before_reading_inputs(monkeypatch):
    from quant.registration import verify

    monkeypatch.setattr("quant.stage4.verify", lambda **kwargs: verify())
    monkeypatch.setattr("quant.stage4.preflight", lambda *a: pytest.fail("market read"))
    with pytest.raises(ValueError, match="sealed"):
        run(dry_run=False)


def test_reservation_is_exclusive_and_failure_never_publishes(tmp_path):
    def fail(stage):
        (stage / "partial").write_text("secret")
        raise ValueError("bad evidence")

    with pytest.raises(ValueError, match="bad evidence"):
        reserve_and_publish(tmp_path, {"id": "rehearsal"}, fail)
    assert not (tmp_path / "results").exists()
    assert (tmp_path / ".private" / "partial").exists()
    assert (tmp_path / "invalid.json").exists()
    with pytest.raises(FileExistsError):
        reserve_and_publish(tmp_path, {}, fail)


def test_joint_publication(tmp_path):
    def success(stage):
        assert (tmp_path / "reserved.json").exists()
        assert not (tmp_path / "results").exists()
        (stage / "paired").write_text("both")

    reserve_and_publish(tmp_path, {"id": "first"}, success)
    assert (tmp_path / "results" / "paired").read_text() == "both"
    with pytest.raises(FileExistsError):
        reserve_and_publish(tmp_path, {"id": "retry"}, success)
    assert json.loads((tmp_path / "reserved.json").read_text())["id"] == "first"


def test_anchor_is_separate_for_every_path_and_mix_uses_only_history():
    idx = pd.to_datetime(
        ["2015-12-30", "2016-12-30", "2017-01-02", "2017-12-29", "2018-01-01"]
    )
    d = pd.DataFrame(
        {
            "gross": [100, 200, 220, 230, 240],
            "net": [100, 150, 180, 190, 200],
            "stress": [100, 125, 140, 150, 155],
            "tri": [100, 100, 110, 120, 130],
            "exposure": [0.2, 0.4, 0.9, 0.9, 0.8],
        },
        index=idx,
    )
    p, w = scored_paths(d, 2017, 2018)
    assert p.index.equals(idx[1:])
    assert p.iloc[0].eq(1).all()
    assert p.iloc[1].net == pytest.approx(1.2)
    assert p.iloc[1].gross == pytest.approx(1.1)
    assert p.iloc[1].mix == pytest.approx(1.03)
    assert w[2018] == pytest.approx((0.4 + 0.9 + 0.9) / 3)
    with pytest.raises(ValueError):
        scored_paths(d.iloc[2:], 2017, 2018)


def test_comparison_cannot_change_verdict():
    primary = {"net": {"total_return": 0.1, "sharpe": 1.0}, "tri": {"sharpe": 1.0}}
    assert verdict(primary) == "pass"
    primary["net"]["total_return"] = 0
    assert verdict(primary) == "reject_family"


def test_read_only_registered_sessions_and_reject_bad_alignment(tmp_path):
    path = tmp_path / "tri.csv"
    path.write_bytes(b"Date,TotalReturnsIndex\n2020-01-02,101\n2020-01-03,102\n\xff")
    dates = pd.date_range("2020-01-02", periods=2)
    levels, _ = read_levels(path, dates)
    assert levels.tolist() == [101, 102]
    with pytest.raises(ValueError):
        read_levels(path, dates + pd.Timedelta(days=1))


def test_prefix_must_match_even_if_final_nav_matches(tmp_path):
    old, new = tmp_path / "a", tmp_path / "b"
    old.write_text("date,nav\n2019-01-01,12\n2019-01-02,20\n")
    new.write_text(old.read_text() + "2020-01-01,30\n")
    check_prefix(new, old, "2019-12-31")
    new.write_text(new.read_text().replace(",12", ",13"))
    with pytest.raises(ValueError):
        check_prefix(new, old, "2019-12-31")


def test_missing_or_incomplete_windows_are_blocked(monkeypatch):
    from quant.stage4.audit import REHEARSAL, check_calendar, session_digest

    dates = pd.bdate_range("2015-01-01", "2021-12-31")
    with pytest.raises(ValueError):
        check_calendar(dates, REHEARSAL)
    monkeypatch.setattr(
        "quant.stage4.audit.DEVELOPMENT_SESSIONS", session_digest(dates)
    )
    check_calendar(dates, REHEARSAL)
    for bad in [
        dates.delete(620),
        dates[:-10],
        dates[1:],
        dates[::-1],
        dates.append(dates[-1:]),
    ]:
        with pytest.raises(ValueError):
            check_calendar(bad, REHEARSAL)


def test_no_market_preflight_on_future_clock():
    from datetime import date

    from quant.registration import verify
    from quant.stage4.audit import Window, authorized_release, preflight

    record = verify()
    with pytest.raises(ValueError, match="sealed"):
        authorized_release(record, date.max)
    with pytest.raises(ValueError, match="sealed"):
        preflight(record, Window.registered(record))


def test_failed_preflight_has_no_reservation(monkeypatch, tmp_path):
    from quant.registration import verify

    monkeypatch.setattr("quant.stage4.verify", lambda **kwargs: verify())
    monkeypatch.setattr("quant.stage4.REPO_ROOT", tmp_path)

    def blocked(*args):
        raise ValueError("bad vintage")

    monkeypatch.setattr("quant.stage4.preflight", blocked)
    with pytest.raises(ValueError, match="bad vintage"):
        run(dry_run=True)
    assert not list(tmp_path.iterdir())


def test_claims_must_reconcile_and_cash_must_settle():
    from decimal import Decimal as D
    from types import SimpleNamespace

    from quant.stage4.audit import reconcile

    day = pd.Timestamp("2020-01-02")
    cfg = SimpleNamespace(capital=100.0)
    d = SimpleNamespace(
        date=day,
        cash=D(100),
        unsettled=D(0),
        positions={},
        rights_value=D(1),
        nav=D(101),
    )
    result = SimpleNamespace(
        ledger=[], daily=[d], splits=[], rights=[SimpleNamespace(date=day, value=D(1))]
    )
    reconcile(result, cfg, {}, {})
    d.unsettled = D(1)
    with pytest.raises(ValueError, match="Unreconciled"):
        reconcile(result, cfg, {}, {})
    d.unsettled = D(0)
    result.rights = []
    with pytest.raises(ValueError, match="Unreconciled"):
        reconcile(result, cfg, {}, {})
