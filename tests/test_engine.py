from datetime import date
from decimal import Decimal as D

import pandas as pd
import pytest
from builders import SESSIONS, build_clean_store

from quant.cli import main
from quant.engine import CostModel, Settings, run_backtest


@pytest.fixture
def store(tmp_path):
    s = build_clean_store(tmp_path)
    bars = s.read("bars").copy()
    bars[["open", "high", "low", "close", "adj_close"]] = 100.0
    bars["volume"] = 10000.0
    s.write("bars", bars)
    return s


class Schedule:
    def __init__(self, targets):
        self.targets = targets

    def on_bar(self, ctx):
        return self.targets.get(SESSIONS.get_loc(ctx.bar_date))


def run(store, targets, days=4, **kwargs):
    opts = {
        "capital": 100000,
        "buffer": 0,
        "spread_bps": 0,
        "impact_bps": 0,
        "adv_days": 1,
        "participation": 1,
    }
    return run_backtest(
        store, Schedule(targets), Settings(**(opts | kwargs)), end=SESSIONS[days - 1]
    )


def test_delivery_costs():
    model = CostModel.load()
    day = date(2026, 3, 1)
    buy = model.charges(day, "buy", D(100000))
    sell = model.charges(day, "sell", D(100000))
    assert (buy.stt, buy.stamp, buy.exchange, buy.sebi, buy.gst, buy.total) == tuple(
        map(D, ["100", "15", "3.07", "0.10", "0.57", "118.74"])
    )
    assert sell.dp == D("15.34")
    assert sell.total == D("119.08")
    assert model.charges(day, "sell", D(100000), dp_paid=True).total == D("103.74")
    old = model.charges(date(2026, 2, 28), "buy", D(100000))
    assert (old.exchange, old.ipft) == (D("2.97"), D(".10"))


def test_round_trip_and_settlement(store):
    r = run(store, {0: {"AAA": 0.5}, 1: {}})
    assert [(x.date, x.side, x.qty) for x in r.ledger] == [
        (SESSIONS[1], "buy", 500),
        (SESSIONS[2], "sell", 500),
    ]
    # 50,000 * (.001 + .00015) + 1.49 exchange + .05 IPFT + .05 SEBI + .29 GST
    assert r.daily[1].cash == D("49940.62")
    assert r.daily[2].cash == r.daily[1].cash
    assert r.daily[2].unsettled == D("49932.78")
    assert r.daily[3].cash == r.daily[3].nav == D("99873.40")
    assert r.daily[3].unsettled == 0
    assert r.closed[0].pnl == D("-126.60")


def test_no_sale_reuse_or_negative_cash(store):
    r = run(store, {0: {"AAA": 1}, 1: {"BBB": 1}, 2: {"BBB": 1}})
    assert r.ledger[0].qty == 998
    assert r.daily[2].cash >= 0
    assert any(x.reason == "cash" and x.date == SESSIONS[2] for x in r.rejected)
    assert r.ledger[-1].date == SESSIONS[3]
    assert all(x.cash >= 0 for x in r.daily)


def test_prior_volume_slippage_and_no_lookahead(store):
    class Signal:
        def on_bar(self, ctx):
            assert ctx.history("AAA", "close", 100).index.max() == ctx.bar_date
            return {"AAA": 1} if ctx.bar_date == SESSIONS[0] else None

    cfg = Settings(
        capital=100000, adv_days=1, participation=0.01, spread_bps=2, impact_bps=10
    )

    def simulate():
        return run_backtest(store, Signal(), cfg, end=SESSIONS[3])

    r = simulate()
    assert r.ledger[0].qty == 100
    assert r.ledger[0].price == D("100.03")
    assert r.ledger[0].slippage == D(3)
    assert r.rejected[0].reason == "participation"
    bars = store.read("bars").copy()
    bars.loc[bars.date >= SESSIONS[1], ["close", "adj_close", "volume", "high"]] *= 2
    bars.loc[bars.date > SESSIONS[1], "open"] *= 2
    store.write("bars", bars)
    assert simulate().ledger == r.ledger


def test_split_dividend_and_pending_order(store):
    store.write(
        "corporate_actions",
        pd.DataFrame(
            [
                ["AAA", SESSIONS[2], "split", 2.0, "test"],
                ["AAA", SESSIONS[3], "dividend", 1.0, "test"],
            ],
            columns=store.read("corporate_actions").columns,
        ),
    )
    r = run(store, {0: {"AAA": 0.4}, 1: {"AAA": 0.2}}, days=5)
    assert [(x.side, x.qty) for x in r.ledger] == [
        ("buy", 200),
        ("sell", 202),
        ("dividend", 198),
    ]
    assert r.daily[3].nav - r.daily[2].nav == 198
    assert r.closed[0].qty == 202
    assert r.closed[0].basis == D("20223.99")


def test_fifo_and_limits(store):
    r = run(
        store,
        {0: {"AAA": 0.2}, 1: {"AAA": 0.5}, 2: {}},
        max_weight=0.4,
        max_turnover=0.25,
    )
    assert [x.qty for x in r.ledger] == [200, 199, 249]
    assert [(x.opened, x.qty) for x in r.closed] == [
        (SESSIONS[1], 200),
        (SESSIONS[2], 49),
    ]
    assert r.daily[-1].positions == {"AAA": 150}


@pytest.mark.parametrize(
    "target",
    [{"AAA": -1}, {"AAA": 0.7, "BBB": 0.4}, {"AAA": float("nan")}, {"XXX": 0.1}],
)
def test_invalid_targets(store, target):
    with pytest.raises(ValueError):
        run(store, {0: target})


def test_warmup_and_locked_open(store):
    r = run(
        store, {0: {"AAA": 1}, 1: {"AAA": 1}}, warmup=1, blocked={(SESSIONS[2], "AAA")}
    )
    assert not r.ledger
    assert r.daily[0].date == SESSIONS[1]
    assert r.rejected[0].reason == "blocked"


def test_cli(store, tmp_path):
    cfg = tmp_path / "test.toml"
    cfg.write_text(
        "start=2024-01-01\nend=2024-01-05\n[settings]\ncapital=500000\nadv_days=1\n[weights]\nAAA=0.5\n"
    )
    out = tmp_path / "result"
    assert (
        main(
            ["backtest", str(cfg), "--data-dir", str(store.root), "--output", str(out)]
        )
        == 0
    )
    ledger = pd.read_csv(out / "ledger.csv")
    # 1% of 10,000 shares each day. Rebalance retries the remaining target.
    assert ledger.qty.tolist() == [100] * 4
    assert len(pd.read_csv(out / "daily.csv")) == 5
    assert (out / "orders_rejected.csv").exists()


def test_cash_and_fifo_reconcile_on_partial_sales(store):
    targets = {0: {"AAA": 0.33}, 1: {"AAA": 0.72}, 2: {"AAA": 0.314}, 3: {}}
    r = run(store, targets, days=6, spread_bps=5, impact_bps=35)
    assert r.ledger == run(store, targets, days=6, spread_bps=5, impact_bps=35).ledger
    assert r.daily[-1].cash == 100000 + sum(x.pnl for x in r.closed)
    assert not r.daily[-1].positions
    for d in r.daily:
        assert d.cash + d.unsettled == 100000 + sum(
            x.net_cash_flow for x in r.ledger if x.date <= d.date
        )
        assert d.nav == d.cash + d.unsettled + 100 * sum(d.positions.values())


def test_adverse_gap_and_missing_open(store):
    bars = store.read("bars").copy()
    bars.loc[(bars.symbol == "AAA") & (bars.date == SESSIONS[1]), "open"] = 200.0
    store.write("bars", bars[~((bars.symbol == "BBB") & (bars.date == SESSIONS[1]))])
    r = run(store, {0: {"AAA": 0.8, "BBB": 0.2}})
    assert r.ledger[0].qty == 499
    assert {x.reason for x in r.rejected} == {"cash", "missing_open"}


def test_no_adv_and_final_order(store):
    r = run(store, {0: {"AAA": 0.2}, 3: {"BBB": 0.2}}, adv_days=2)
    assert not r.ledger
    assert [x.reason for x in r.rejected] == ["no_adv", "end_of_data"]


def test_blocked_toml_dates_are_enforced(store, tmp_path):
    cfg = tmp_path / "blocked.toml"
    cfg.write_text(
        'start=2024-01-01\nend=2024-01-02\n[settings]\nadv_days=1\nrebalance_every=5\nblocked=[{date=2024-01-02,symbol="AAA"}]\n[weights]\nAAA=0.2\n'
    )
    out = tmp_path / "blocked"
    assert (
        main(
            ["backtest", str(cfg), "--data-dir", str(store.root), "--output", str(out)]
        )
        == 0
    )
    assert pd.read_csv(out / "orders_rejected.csv").reason.tolist() == ["blocked"]


def test_split_is_auditable_without_cash_movement(store):
    store.write(
        "corporate_actions",
        pd.DataFrame(
            [["AAA", SESSIONS[2], "split", 2.0, "test"]],
            columns=store.read("corporate_actions").columns,
        ),
    )
    r = run(store, {0: {"AAA": 0.4}})
    assert r.daily[2].nav == r.daily[1].nav
    assert r.portfolio.average_cost("AAA") == D("100.11875")
    assert [(s.symbol, s.before, s.after) for s in r.splits] == [("AAA", 200, 400)]


def test_whole_share_bonus_policy():
    from quant.engine.portfolio import Lot, Portfolio

    book = Portfolio(100)
    book.lots["AAA"].extend(
        [Lot(SESSIONS[0], D(1), D(20)), Lot(SESSIONS[1], D(2), D(45))]
    )
    with pytest.raises(ValueError, match="fractional"):
        book.split("AAA", D("1.5"))
    book.split("AAA", D("1.5"), floor_bonus=True)
    assert book.quantity("AAA") == 4
    assert book.average_cost("AAA") == D("16.25")
    assert book.cash == 100
    assert not book.ledger
    with pytest.raises(ValueError):
        book.split("AAA", D("0.3"), floor_bonus=True)
    book.lots["BBB"].append(Lot(SESSIONS[0], D(3), D(10)))
    book.split("BBB", D("1.3333333333333333"), floor_bonus=True)
    assert book.quantity("BBB") == 4


def test_rebalance_band_keeps_entries_and_exits():
    from types import SimpleNamespace

    from quant.engine.broker import plan

    cfg = Settings(rebalance_band=0.02)
    snap = SimpleNamespace(
        date=SESSIONS[0], nav=D(10000), positions={"A": 10, "B": 10, "C": 1, "E": 10}
    )
    prices = dict.fromkeys("ABCDE", D(100))
    targets = {"A": 0.12, "B": 0.08, "D": 0.01, "E": 0.13}
    orders = plan(snap, targets, prices, {}, cfg)
    assert {o.symbol: o.qty for o in orders} == {"C": 1, "D": 1, "E": 3}
    assert len(plan(snap, targets, prices, {}, Settings())) == 5
    with pytest.raises(ValueError):
        Settings(rebalance_band=-0.01)


def test_held_symbols_follow_execution(store):
    seen = []

    class Strategy:
        def on_bar(self, ctx):
            seen.append(ctx.held)
            return {"AAA": 0.2, "BBB": 0.2} if len(seen) == 1 else {}

    run_backtest(
        store,
        Strategy(),
        Settings(adv_days=1, blocked=frozenset({(SESSIONS[1], "BBB")})),
        end=SESSIONS[2],
    )
    assert seen == [frozenset(), frozenset({"AAA"}), frozenset()]
