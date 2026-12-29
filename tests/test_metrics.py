import json
from decimal import Decimal as D

import pandas as pd
import pytest
from builders import SESSIONS, build_clean_store

from quant.cli import main
from quant.engine.portfolio import Disposal
from quant.metrics.benchmark import buy_and_hold, read_tri
from quant.metrics.performance import confidence, performance, relative
from quant.tax import estimate


def test_compounding_and_drawdown():
    nav = pd.Series(
        [100.0, 120.0, 90.0, 108.0, 120.0],
        index=pd.date_range("2024-01-01", periods=5, freq="100D"),
    )
    m = performance(nav, 0)
    assert m["total_return"] == pytest.approx(0.2)
    assert m["cagr"] == pytest.approx(1.2 ** (365.25 / 400) - 1)
    assert m["max_drawdown"] == pytest.approx(-0.25)
    assert m["underwater"] == 2
    assert relative(nav, nav, 0)["beta"] == pytest.approx(1)
    assert relative(nav, nav, 0)["information_ratio"] is None
    assert confidence(nav, 0) == confidence(nav, 0)


def test_single_and_flat():
    for n in [1, 12]:
        nav = pd.Series(100.0, index=SESSIONS[:n])
        p = performance(nav, 0)
        assert p["sharpe"] is None and p["calmar"] is None
        assert p["total_return"] == 0
        json.dumps(p, allow_nan=False)


def test_tri_compounding_and_missing(tmp_path):
    f = tmp_path / "tri.csv"
    f.write_text(
        "Index Name,Date,Total Returns Index\nNIFTY 50,01 Jan 2024,100\nNIFTY 50,02 Jan 2024,120\nNIFTY 50,03 Jan 2024,110\n"
    )
    levels = read_tri(f, SESSIONS[:3])
    assert buy_and_hold(levels, 500).tolist() == pytest.approx([500, 600, 550])
    with pytest.raises(ValueError):
        read_tri(f, SESSIONS[:4])
    f.write_text("Date,Close\n2024-01-01,123\n")
    with pytest.raises(ValueError):
        read_tri(f, SESSIONS[:1])


def sale(opened, sold, gain):
    return Disposal(
        "AAA",
        pd.Timestamp(opened),
        pd.Timestamp(sold),
        D(10),
        D(200000),
        D(200000 + gain),
        D(gain),
    )


def test_tax_anniversary_setoff_and_reset():
    items = [
        sale("2024-04-01", "2025-04-01", 10000),
        sale("2024-04-01", "2025-04-02", 145000),
        sale("2025-04-02", "2025-04-03", -20000),
        sale("2025-04-02", "2026-04-01", 10000),
    ]
    rows = estimate(items)
    assert [r["tax"] for r in rows] == [1300, 2080]
    assert rows[0]["short"] == -10000 and rows[0]["long"] == 145000


def test_long_loss_cannot_offset_short():
    rows = estimate(
        [
            sale("2023-01-01", "2025-04-02", -100000),
            sale("2025-04-01", "2025-04-02", 10000),
        ]
    )
    assert rows[0]["tax"] == 2080


def test_report_and_tri_tracking(tmp_path):
    store = build_clean_store(tmp_path / "market")
    cfg = tmp_path / "demo.toml"
    cfg.write_text(
        'start=2024-01-01\nend=2024-02-09\n[report]\ntri="tri.csv"\n[settings]\nadv_days=1\nrebalance_every=5\n[weights]\nAAA=0.5\n'
    )
    pd.DataFrame({"Date": SESSIONS, "TotalReturnsIndex": range(100, 130)}).to_csv(
        tmp_path / "tri.csv", index=False
    )
    out = tmp_path / "out"
    assert (
        main(
            ["backtest", str(cfg), "--data-dir", str(store.root), "--output", str(out)]
        )
        == 0
    )
    assert json.loads((out / "run.json").read_text())["strategy"] is None
    summary = json.loads((out / "summary.json").read_text())
    nav = pd.read_csv(out / "nav.csv")
    assert nav.net.tolist() == pd.read_csv(out / "daily.csv").nav.tolist()
    assert nav.benchmark.iloc[-1] == pytest.approx(645000)
    assert summary["benchmark"] == "NIFTY 50 TRI"
    assert summary["tracking_error_bps"] < 0.01
    assert nav.gross.iloc[-1] > nav.net.iloc[-1] > nav.stress.iloc[-1]
    html = (out / "report.html").read_text(encoding="utf8")
    assert f"{summary['metrics']['net']['total_return']:.2%}" in html
    assert "NIFTY 50 TRI" in html and "<svg" in html and "Post-tax" in html
    assert (out / "trades.csv").exists()
    assert "AAA" in html
    assert summary["weights"] == {"AAA": 0.5}
    assert summary["benchmark_info"]["extra_dates"] == []


def test_stt_is_added_back_once_across_fifo_sales():
    from quant.engine.costs import Charges
    from quant.engine.portfolio import Portfolio

    p = Portfolio(10000)
    p.trade(SESSIONS[0], "AAA", "buy", 10, D(100), Charges(stt=D(1)), 0)
    for i in [1, 2]:
        p.trade(SESSIONS[i], "AAA", "sell", 5, D(200), Charges(stt=D(1)), 0)
    assert estimate(p.closed)[0]["short"] == 1000


def test_official_year():
    from quant.metrics.benchmark import official_baseline

    report = official_baseline()
    assert report["published"] == 0.1188
    assert report["computed"] == pytest.approx(0.118725836)
    assert abs(report["error_bps"]) < 1


def test_tri_sync_validates_before_replacing_cache(tmp_path, monkeypatch):
    import requests

    store = build_clean_store(tmp_path)
    data = [
        {
            "Date": d.strftime("%d %b %Y"),
            "Index Name": "Nifty 50",
            "TotalReturnsIndex": str(200 + i),
        }
        for i, d in enumerate(SESSIONS)
    ]

    def respond(*args, **kwargs):
        resp = requests.Response()
        resp.status_code = 200
        resp._content = json.dumps(data).encode()
        return resp

    monkeypatch.setattr(requests.Session, "post", respond)
    args = ["data", "tri", "--data-dir", str(store.root)]
    assert main(args) == 0
    f = store.raw_dir / "nifty50_tri.csv"
    assert read_tri(f, SESSIONS).iloc[0] == 200
    data.pop()
    assert main(args) == 1
    assert read_tri(f, SESSIONS).iloc[-1] == 229


def test_deflation_and_confidence():
    from quant.metrics.performance import deflated_sharpe

    nav = pd.Series([100 + i + (-1) ** i * 3 for i in range(30)], index=SESSIONS)
    assert deflated_sharpe(nav, 0, []) is None
    assert 0 < deflated_sharpe(nav, 0, [0.1, 0.3, 0.9]) < 1
    assert confidence(nav, 0) == confidence(nav, 0)
    assert len(confidence(nav, 0)["cagr"]) == 2


def test_extra_tri_dates_and_calendar_year_check(tmp_path):
    from quant.metrics.benchmark import benchmark_info

    path = tmp_path / "tri.csv"
    path.write_text(
        "Date,TotalReturnsIndex\n2024-12-31,10000\n2025-01-01,11000\n2025-12-31,11188\n"
    )
    levels = read_tri(path, pd.to_datetime(["2024-12-31", "2025-12-31"]))
    info = benchmark_info(levels)
    assert info["extra_dates"] == ["2025-01-01"]
    assert info["daily_2025"] == pytest.approx(0.1188)


def test_partial_tri_leaves_no_incomplete_run(tmp_path):
    store = build_clean_store(tmp_path / "store")
    cfg = tmp_path / "demo.toml"
    cfg.write_text(
        'start=2024-01-01\nend=2024-01-05\n[report]\ntri="tri.csv"\n[weights]\nAAA=0.5\n'
    )
    (tmp_path / "tri.csv").write_text("Date,TotalReturnsIndex\n2024-01-01,100\n")
    out = tmp_path / "result"
    assert (
        main(
            ["backtest", str(cfg), "--data-dir", str(store.root), "--output", str(out)]
        )
        == 1
    )
    assert not out.exists()
