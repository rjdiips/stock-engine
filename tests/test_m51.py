"""Regression probes for the M5.1 implementation supplement."""

from decimal import Decimal as D
from hashlib import sha256
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from quant.data.pit import normalise_bars
from quant.engine.backtest import BarContext
from quant.engine.broker import OpenPriceSlippage, Order, Settings
from quant.engine.costs import ZERO, Charges, CostModel
from quant.engine.portfolio import Entry
from quant.m51.actions import checked_actions
from quant.m51.engine import Broker, Portfolio, run_backtest
from quant.m51.engine import NativePortal as DataPortal
from quant.m51.statistics import paired_blocks
from quant.stage4.audit import REHEARSAL, check_calendar, reconcile
from quant.strategies import Signal

dates = pd.bdate_range("2018-01-01", periods=128)
day = dates[0]


def store(symbols, prices, ratio):
    days = dates[: len(prices)]
    bars = pd.concat(
        [
            pd.DataFrame(
                {
                    "date": days,
                    "symbol": s,
                    "volume": 1000000,
                    "open": prices,
                    "high": prices,
                    "low": prices,
                    "close": prices,
                }
            )
            for s in symbols
        ]
    )
    actions = pd.DataFrame(
        [
            {
                "symbol": symbols[-1],
                "ex_date": days[-1],
                "type": "split",
                "value": ratio,
                "source": "test",
            }
        ]
    )
    b, a = normalise_bars(bars, actions)
    tables = {
        "calendar": pd.DataFrame({"date": days}),
        "bars": b,
        "corporate_actions": a,
    }
    return SimpleNamespace(
        read=tables.__getitem__, universe_on=lambda *args: tuple(symbols)
    )


def fill(ratio):
    data = store(["AAA"], np.full(22, 10.0), ratio)
    rule = SimpleNamespace(
        on_bar=lambda ctx: {"AAA": 1} if ctx.bar_date == dates[19] else None
    )
    result = run_backtest(data, rule, Settings(warmup=19), end=dates[20])
    return result.ledger[0].qty


def selections(ratio):
    symbols = tuple("ABCDEFGHIJK")
    prices = np.round(108 + np.random.default_rng(4).integers(0, 1000, 128) * 0.05, 2)
    ctx = BarContext(
        dates[126], symbols, DataPortal(store(symbols, prices, ratio), dates[126]), True
    )
    return set(Signal("retain_positions").on_bar(ctx))


def portfolio(quantities, ratio):
    p = Portfolio(500000)
    for q in quantities:
        p.trade(day, "X", "buy", q, D(100), Charges(), ZERO)
    p.split("X", ratio, floor_bonus=True)
    return p


def events(subject, n):
    ids = ["INE123456789", "INE123499999"]
    b = pd.DataFrame({"date": [day] * n, "isin": ids[:n], "symbol": list("XY")[:n]})
    r = pd.DataFrame(
        [{"exDate": "01-Jan-2018", "symbol": "X", "isin": ids[0], "subject": subject}]
    )
    a, e, _ = checked_actions(b, r)
    return list(a.value), len(e)


def test_future_bonus_cannot_change_earlier_fill_or_tied_selection():
    assert fill(1.0) == fill(1 + 1 / 7) == 10000
    assert selections(1.0) == selections(1 + 1 / 3) == set("ABCDEFGHIJ")


def test_cached_signals_cannot_advance_or_mutate_the_view():
    portal = DataPortal(store(["AAA"], np.full(22, 10.0), 1 + 1 / 7), dates[21])
    portal._execution()
    view = portal.with_as_of(dates[19])
    assert max(view._execution()) == dates[19]
    assert view.corporate_actions().empty
    assert view.bars().date.max() == dates[19]
    panel = view.close_panel(("AAA",))
    panel.iloc[-1, 0] = 500
    assert view.close_panel(("AAA",)).iloc[-1, 0] == 10
    with pytest.raises(ValueError):
        view.with_as_of(dates[21])


def test_partial_sale_and_complete_liquidation_preserve_inventory_and_basis():
    p = portfolio([42, 34, 53], D("1.5"))
    assert p.quantity("X") == 193
    p.trade(day, "X", "sell", 167, D(100), Charges(), ZERO)
    assert p.quantity("X") == 26
    p.trade(day, "X", "sell", 26, D(100), Charges(), ZERO)
    assert not p.lots and sum(row.basis for row in p.closed) == 12900


def test_bonus_full_exit():
    ratio = D(str(1 + 1 / 3))
    p = portfolio([3], ratio)
    broker = Broker(
        p, Settings(floor_bonus=True), CostModel.load(), OpenPriceSlippage(5, 20)
    )
    broker.execute(
        dates[1], [Order(day, "X", "sell", 3, 100000)], {"X": D(75)}, {"X": ratio}
    )
    assert p.quantity("X") == 0 and not broker.rejected and p.ledger[-1].qty == 4


@pytest.mark.parametrize(
    "subject",
    [
        "Capital reduction",
        "Right Issue 1:4",
        "spinoff",
        "Dividend Rs 2 per share + special dividend Rs 3/-",
    ],
)
def test_unrecognized_or_partially_parsed_event_stops_review(subject):
    with pytest.raises(ValueError):
        events(subject, 1)


def test_dividends_must_map_once():
    assert events("Dividend Rs 2 per share + special dividend Rs 3 per share", 1) == (
        [5.0],
        0,
    )
    with pytest.raises(ValueError, match="Ambiguous"):
        events("Dividend Rs 2 per share", 2)
    with pytest.raises(ValueError, match="Unmapped"):
        checked_actions(
            pd.DataFrame({"date": [day], "symbol": ["X"], "isin": ["INE123456789"]}),
            pd.DataFrame(
                [
                    {
                        "exDate": "02-Jan-2018",
                        "isin": "INE123456789",
                        "symbol": "X",
                        "subject": "Dividend Rs 2 per share",
                    }
                ]
            ),
        )


def test_unmodelled_event_is_terminal_before_robustness_statistics():
    from quant.m51.validation import held_events

    result = SimpleNamespace(
        daily=[
            SimpleNamespace(date=day, positions={"X": 5}),
            SimpleNamespace(date=dates[1], positions={}),
        ],
        rights=[],
    )
    notice = pd.DataFrame(
        {"date": [dates[1]], "symbol": ["X"], "subject": ["scheme of arrangement"]}
    )
    with pytest.raises(ValueError, match="Unmodelled"):
        list(held_events(result, notice))


def test_reconciliation_rejects_balanced_but_fictitious_cash():
    bogus = Entry(day, "X", "buy", 1, D(100), D(100), Charges(), ZERO, ZERO)
    daily = SimpleNamespace(
        date=day,
        cash=D(500000),
        positions={"X": 1},
        unsettled=ZERO,
        rights_value=ZERO,
        nav=D(500100),
    )
    with pytest.raises(ValueError, match="cash flow"):
        reconcile(
            SimpleNamespace(daily=[daily], ledger=[bogus], rights=[], splits=[]),
            Settings(),
            {day: {"X": D(100)}},
            {},
        )


def test_sparse_calendar_cannot_pass_endpoint_checks():
    with pytest.raises(ValueError):
        check_calendar(
            pd.to_datetime(
                [
                    "2015-01-01",
                    "2016-12-30",
                    "2017-01-02",
                    "2018-01-01",
                    "2019-01-01",
                    "2020-01-01",
                    "2021-12-31",
                ]
            ),
            REHEARSAL,
        )


def test_labels_must_match_before_resampling():
    series = pd.Series(np.arange(128) / 1000, index=dates)
    with pytest.raises(ValueError, match="Misaligned"):
        paired_blocks(series, series.shift(1, freq="D"), 1)
    with pytest.raises(ValueError, match="Misaligned"):
        paired_blocks(series[::-1], series[::-1], 1)
    assert paired_blocks(series, series, 1, draws=100)["gap_ci"] == [0.0, 0.0]


def test_line_endings_preserve_exact_locked_hashes(tmp_path):
    from quant.m51.validation import check_bytes

    digest = sha256(b"abc\r\n").hexdigest()
    path = tmp_path / "input.toml"
    path.write_bytes(b"abc\n")
    check_bytes(path, digest)
    path.write_bytes(b"ABC\n")
    with pytest.raises(ValueError):
        check_bytes(path, digest)
    path = tmp_path / "nav.csv"
    path.write_bytes(b"abc\n")
    with pytest.raises(ValueError):
        check_bytes(path, digest)


def test_prefix_drift_occurs_before_any_reservation(tmp_path, monkeypatch):
    from quant import stage4
    from quant.registration import verify

    monkeypatch.setattr("quant.stage4.verify", lambda **kwargs: verify())
    monkeypatch.setattr("quant.stage4.REPO_ROOT", tmp_path)
    monkeypatch.setattr(stage4, "preflight", lambda *a: object())

    def fail(*args, **kwargs):
        assert kwargs["prefix"]
        raise ValueError("prefix drift")

    monkeypatch.setattr(stage4, "replay_books", fail)
    with pytest.raises(ValueError, match="prefix drift"):
        stage4.run(dry_run=True)
    assert not list(tmp_path.iterdir())


def test_shared_cache_commands_stop_before_reads(monkeypatch):
    from quant import cli

    monkeypatch.setattr(cli, "cmd_backtest", lambda args: pytest.fail("market read"))
    monkeypatch.setattr(cli, "cmd_info", lambda args: pytest.fail("market read"))
    assert cli.main(["backtest", "anything.toml"]) == 1
    assert cli.main(["data", "info"]) == 1


def test_missing_claim_or_tampered_fee_fails_independent_checks():
    from dataclasses import replace

    from quant.engine.rights import Offer, RightsPlan
    from quant.m51.checks import verify_claims, verify_disposals

    cfg = Settings(warmup=1, adv_days=1)
    costs = CostModel.load()
    data = store(["AAA"], np.full(6, 10.0), 1.0)
    strategy = SimpleNamespace(
        on_bar=lambda ctx: {"AAA": 0.1} if ctx.bar_date == dates[1] else None
    )
    rights = RightsPlan([Offer("AAA", dates[3], 1, 4, 5)], {})
    book = run_backtest(data, strategy, cfg, rights=rights, costs=costs)
    prices = {dates[3]: {"AAA": D(10)}}
    verify_claims(book, rights, prices, cfg, costs)
    verify_disposals(book, costs)
    book.rights.clear()
    with pytest.raises(ValueError, match="Rights"):
        verify_claims(book, rights, prices, cfg, costs)
    book.ledger[0] = replace(book.ledger[0], fees=Charges())
    with pytest.raises(ValueError, match="fees"):
        verify_disposals(book, costs)


def test_prefix_book_uses_verified_exceptions_and_stops_at_anchor(
    tmp_path, monkeypatch
):
    from quant import stage4

    store = SimpleNamespace(
        exceptions=pd.DataFrame(columns=["date", "symbol", "subject"])
    )
    prepared = (store, None, pd.Series([1, 2], index=dates[:2]), {}, None)
    record = {"window": {"anchor": str(day.date())}}

    def portal(obj, end):
        assert obj is store and end == day
        return SimpleNamespace(_execution=dict)

    monkeypatch.setattr(stage4, "NativePortal", portal)
    assert list(stage4.replay_books(tmp_path, prepared, record, prefix=True)) == []


def test_later_reference_is_never_needed_for_an_isolated_basket(tmp_path, monkeypatch):
    from pathlib import Path

    from builders import build_clean_store

    from quant import cli

    store = build_clean_store(tmp_path / "isolated")
    cfg = tmp_path / "sample.toml"
    dates = store.read("calendar").date
    cfg.write_text(
        f"start={dates.min().date()}\nend={dates.max().date()}\n[settings]\nadv_days=1\n[weights]\nAAA=0.2\n"
    )
    original = Path.open

    def checked(path, *args, **kwargs):
        if path.name == "nifty50_tri_2025.csv":
            pytest.fail("later benchmark")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", checked)
    out = tmp_path / "out"
    assert (
        cli.main(
            ["backtest", str(cfg), "--data-dir", str(store.root), "--output", str(out)]
        )
        == 0
    )
    assert "calendar 2025" not in (out / "report.html").read_text(encoding="utf8")
