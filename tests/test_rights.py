from decimal import Decimal as D

import pytest
from builders import SESSIONS, build_clean_store

from quant.engine import CostModel, Settings, run_backtest
from quant.engine.rights import Offer, RightsPlan


def simulate(tmp_path, offers, *, buy=0, exit_day=1):
    store = build_clean_store(tmp_path / "market")
    bars = store.read("bars").copy()
    bars[["open", "high", "low", "close", "adj_close"]] = 100.0
    bars["volume"] = 100000.0
    store.write("bars", bars)

    class Strategy:
        def on_bar(self, ctx):
            if ctx.bar_date == SESSIONS[buy]:
                return {"AAA": 0.53}
            if ctx.bar_date == SESSIONS[exit_day]:
                return {}

    cfg = Settings(
        capital=10000, adv_days=1, participation=1, spread_bps=0, impact_bps=0
    )
    return run_backtest(
        store, Strategy(), cfg, end=SESSIONS[5], rights=RightsPlan(offers, {})
    )


def test_pre_open_position_and_next_open_sale(tmp_path):
    offer = Offer(
        "AAA",
        SESSIONS[2],
        1,
        15,
        80,
        "AAA-RE",
        SESSIONS[3],
        D(25),
        10000,
        SESSIONS[4],
        D(30),
    )
    r = simulate(tmp_path, [offer])
    assert r.daily[2].positions == {}
    assert r.daily[2].rights_value == 60
    assert r.daily[3].rights_value == 75
    assert r.daily[4].rights_value == 0
    sale = r.ledger[-1]
    assert (sale.side, sale.symbol, sale.qty, sale.gross) == (
        "rights_sale",
        "AAA-RE",
        3,
        90,
    )
    assert sale.fees == CostModel.load().charges(SESSIONS[4].date(), "sell", D(90))
    assert r.daily[4].unsettled == sale.net_cash_flow
    assert r.daily[4].cash == r.daily[3].cash
    assert r.daily[5].cash == r.daily[4].cash + sale.net_cash_flow
    assert len(r.closed) == 1 and r.closed[0].qty == 53
    assert r.daily[4].turnover == 90


def test_ex_day_buyer_is_ineligible(tmp_path):
    r = simulate(tmp_path, [Offer("AAA", SESSIONS[2], 1, 15, 80)], buy=1, exit_day=4)
    assert not r.rights
    assert r.daily[2].positions["AAA"] == 53


def test_separate_tranches_lapse_without_inventing_income(tmp_path):
    offers = [
        Offer("AAA", SESSIONS[2], 4, 25, 80),
        Offer("AAA", SESSIONS[2], 2, 25, 90),
    ]
    r = simulate(tmp_path, offers)
    assert [(x.status, x.qty, x.intrinsic) for x in r.rights] == [
        ("lapse", 8, 160),
        ("lapse", 4, 40),
    ]
    assert not any(d.rights_value for d in r.daily)
    assert len(r.ledger) == 2


def test_unreviewed_held_issue_stops_replay(tmp_path):
    with pytest.raises(ValueError, match="Unreviewed"):
        simulate(tmp_path, [Offer("AAA", SESSIONS[2], 0, 0, 0)])


def test_future_quote_does_not_change_earlier_marks(tmp_path):
    from dataclasses import replace

    offer = Offer(
        "AAA",
        SESSIONS[2],
        1,
        15,
        80,
        "AAA-RE",
        SESSIONS[3],
        D(25),
        10000,
        SESSIONS[4],
        D(30),
    )
    base = simulate(tmp_path / "base", [offer])
    shocked = simulate(tmp_path / "shock", [replace(offer, close=D(50), opening=D(60))])
    assert base.daily[:3] == shocked.daily[:3]
    assert base.daily[3].cash == shocked.daily[3].cash
    assert base.daily[3].nav != shocked.daily[3].nav


def test_no_whole_rights_or_insufficient_volume(tmp_path):
    from dataclasses import replace

    offer = Offer(
        "AAA",
        SESSIONS[2],
        1,
        100,
        80,
        "AAA-RE",
        SESSIONS[3],
        D(25),
        1,
        SESSIONS[4],
        D(30),
    )
    result = simulate(tmp_path / "tiny", [offer])
    assert [row.status for row in result.rights] == ["fraction"]
    assert len(result.ledger) == 2
    with pytest.raises(ValueError, match="Cannot sell"):
        simulate(tmp_path / "oversized", [replace(offer, denominator=15)])
