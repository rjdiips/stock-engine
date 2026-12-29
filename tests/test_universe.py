import io
import zipfile

import pandas as pd
import pytest
from builders import SESSIONS

from quant.data.archive import parse_archive
from quant.data.universe import membership, reconcile


def archive(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("sample.csv", text)
    return buf.getvalue()


def test_legacy_and_stale():
    raw = archive(
        "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\nABC,EQ,10,12,9,11,11,9,10,110,29-MAR-2019,3,INE123A01019,\n"
    )
    row = parse_archive(raw, pd.Timestamp("2019-03-29")).iloc[0]
    short = archive(
        zipfile.ZipFile(io.BytesIO(raw))
        .read("sample.csv")
        .decode()
        .replace("29-MAR-2019", "29-Mar-19")
    )
    pd.testing.assert_series_equal(
        parse_archive(short, pd.Timestamp("2019-03-29")).iloc[0], row
    )
    with pytest.raises(ValueError, match="date"):
        parse_archive(short, pd.Timestamp("2019-03-28"))
    assert row.turnover == 110 and row.symbol == "ABC" and row["isin"] == "INE123A01019"
    with pytest.raises(ValueError, match="date"):
        parse_archive(raw, pd.Timestamp("2019-03-28"))


def test_udiff():
    raw = archive(
        "TradDt,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal\n2026-02-01,INE123A01019,ABC,EQ,10,12,9,11,9,10,110\n"
    )
    row = parse_archive(raw, pd.Timestamp("2026-02-01")).iloc[0]
    assert row.turnover == 110 and row.prev_close == 9 and row.series == "EQ"


def market():
    return pd.DataFrame(
        [
            (day, s, "INE" + str(i) + "AB01001", "EQ", 100.0, v)
            for day in SESSIONS[:6]
            for i, (s, v) in enumerate([("AAA", 100.0), ("BBB", 90.0), ("CCC", 80.0)])
        ],
        columns=["date", "symbol", "isin", "series", "volume", "turnover"],
    )


def test_ranking_buffer_and_future_mutation():
    bars = market()
    bars.loc[(bars.symbol == "CCC") & (bars.date >= SESSIONS[2]), "turnover"] = 120.0
    m = membership(bars, SESSIONS[:6], lookback=2, size=2, buffer=1)
    assert not m.loc[m.date == SESSIONS[0], "member"].any()
    assert m.loc[(m.date == SESSIONS[3]) & m.member, "symbol"].tolist() == [
        "AAA",
        "BBB",
    ]
    future = bars.date > SESSIONS[3]
    bars.loc[future, "turnover"] = 0
    later = membership(bars, SESSIONS[:6], lookback=2, size=2, buffer=1)
    pd.testing.assert_frame_equal(
        m[m.date <= SESSIONS[3]], later[later.date <= SESSIONS[3]]
    )


def test_series_changes_gaps_and_funds():
    bars = market()
    bars.loc[bars.symbol == "AAA", "isin"] = "INF000000001"
    bars.loc[(bars.symbol == "BBB") & (bars.date == SESSIONS[2]), "series"] = "BE"
    m = membership(bars, SESSIONS[:6], lookback=2, size=2, buffer=0)
    assert set(m[m.member].symbol) == {"BBB", "CCC"}
    assert not m.loc[(m.symbol == "BBB") & m.date.isin(SESSIONS[2:4]), "member"].any()
    assert m.loc[m.series == "BE", "t2t"].all()
    with pytest.raises(ValueError, match="session"):
        membership(
            bars[bars.date != SESSIONS[1]], SESSIONS[:6], lookback=2, size=2, buffer=0
        )


def test_calendar_requires_confirmed_equity_rows():
    dates = SESSIONS[:3]
    with pytest.raises(ValueError):
        reconcile(dates[:2], dates, lambda d: market().iloc[:3])
    result = reconcile(dates[:2], dates, lambda d: market()[market().date == d])
    assert result.date.tolist() == list(dates)
    assert result.added.tolist() == [False, False, True]
    with pytest.raises(ValueError):
        reconcile(dates, dates[:2], lambda d: None)


def test_action_mapping_and_split_units():
    from quant.data.adjustments import historical_bars
    from quant.data.pit import actions_for, normalise_bars

    bars = market().query("symbol=='AAA'").copy()
    bars["open"] = bars["high"] = bars["low"] = bars["close"] = [
        100.0,
        100.0,
        50.0,
        50.0,
        50.0,
        50.0,
    ]
    records = pd.DataFrame(
        [
            {
                "symbol": "RENAMED",
                "isin": bars["isin"].iloc[0],
                "subject": "Bonus 1:1",
                "exDate": "03-Jan-2024",
            },
            {
                "symbol": "AAA",
                "isin": bars["isin"].iloc[0],
                "subject": "Dividend Rs 1 Per Share / Special Dividend - Rs 2 Per Share",
                "exDate": "02-Jan-2024",
            },
        ]
    )
    actions, other = actions_for(bars, records)
    assert other.empty
    scaled, events = normalise_bars(bars, actions)
    assert events.loc[events.type == "dividend", "value"].item() == 1.5
    assert scaled.close.tolist() == [50.0] * 6
    assert (
        historical_bars(scaled, events, adjusted=False).close.tolist()
        == bars.close.tolist()
    )
    assert scaled.adj_close.iloc[0] == pytest.approx(48.5)
    records.loc[1, "subject"] = "Dividend amount unknown"
    with pytest.raises(ValueError):
        actions_for(bars, records)


def test_engine_honours_membership_including_exits(tmp_path):
    from builders import build_clean_store

    from quant.data.pit import PITStore
    from quant.engine import Settings, run_backtest

    build_clean_store(tmp_path)
    u = market().query("symbol!='CCC'")
    u["member"] = ((u.symbol == "AAA") & (u.date < SESSIONS[1])) | (
        (u.symbol == "BBB") & (u.date >= SESSIONS[1])
    )
    u.to_parquet(tmp_path / "membership.parquet")
    store = PITStore(tmp_path)

    class Rotate:
        def on_bar(self, ctx):
            assert ctx.universe == (
                ("AAA",) if ctx.bar_date == SESSIONS[0] else ("BBB",)
            )
            if ctx.bar_date == SESSIONS[0]:
                with pytest.raises(ValueError, match="universe"):
                    ctx.history("BBB", "close", 1)
            return {ctx.universe[0]: 0.25}

    r = run_backtest(
        store, Rotate(), Settings(adv_days=1, participation=1), end=SESSIONS[3]
    )
    assert [(x.symbol, x.side) for x in r.ledger[:3]] == [
        ("AAA", "buy"),
        ("AAA", "sell"),
        ("BBB", "buy"),
    ]

    class Invalid:
        def on_bar(self, ctx):
            return {"BBB": 0.1}

    with pytest.raises(ValueError, match="universe"):
        run_backtest(store, Invalid(), end=SESSIONS[3])


def test_offline_build_and_replay(tmp_path):
    from builders import build_clean_store

    from quant.data.pit import PITStore, build_pit
    from quant.data.portal import DataPortal

    store = build_clean_store(tmp_path / "market")
    raw = store.raw_dir / "equities"
    raw.mkdir(parents=True)
    dates = SESSIONS[:6]
    store.write("calendar", pd.DataFrame({"date": dates}))
    pd.DataFrame({"Date": dates, "TotalReturnsIndex": range(100, 106)}).to_csv(
        store.raw_dir / "nifty50_tri.csv", index=False
    )
    for d in dates:
        (raw / f"{d:%Y%m%d}.zip").write_bytes(
            archive(
                "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
                f"ABC,EQ,10,12,9,11,11,9,10,110,{d:%d-%b-%Y},3,INE123A01019,\n"
            )
        )
    (raw / "actions-2024.json").write_text(
        '[{"subject":"AGM","symbol":"ABC","exDate":"02-Jan-2024","isin":"INE123A01019"}]'
    )
    out = tmp_path / "pit"
    build_pit(store, dates[0], dates[-1], out, size=1, lookback=2, buffer=0)
    snapshot = PITStore(out)
    assert snapshot.verify()["sessions"] == 6
    portal = DataPortal(snapshot, dates[1])
    assert portal.universe() == ("ABC",)
    assert portal.with_as_of(dates[0]).universe() == ()
    (out / "exceptions.csv").write_text("modified")
    with pytest.raises(ValueError, match="changed"):
        snapshot.verify()


@pytest.mark.parametrize(
    ("subject", "kind", "value"),
    [
        (
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share",
            "split",
            10,
        ),
        (
            "Bonus 1:1/Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share",
            "split",
            10,
        ),
        (
            "Final Dividend Rs 6/- Plus Special Dividend Rs 4/- Per Share",
            "dividend",
            10,
        ),
        ("Annual General Meeting/Dividend - Rs 1.30 Per", "dividend", 1.3),
        ("Fv Splt Frm Rs 10 To Re 1", "split", 10),
        ("Annual General Meeting/ Divdend - Re 0.50/- Per Share", "dividend", 0.5),
        (
            "Dividend-Rs.8.50 Per Share (Including Special Dividend Of Rs.2/- Per Share).",
            "dividend",
            8.5,
        ),
    ],
)
def test_extended_event_formats(subject, kind, value):
    from quant.data.pit import actions_for

    bars = market().query("symbol=='AAA'")
    records = pd.DataFrame(
        [
            {
                "symbol": "AAA",
                "isin": bars["isin"].iloc[0],
                "exDate": "03-Jan-2024",
                "subject": subject,
            }
        ]
    )
    events, _ = actions_for(bars, records)
    assert events[["type", "value"]].values.tolist() == [[kind, value]]
