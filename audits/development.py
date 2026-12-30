"""Independent cross-check of one existing rehearsal. No engine or live store imports."""

import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "runs/stage4-vintages/dry/d4923a3147bc4f6c8f8b97cf8a0bc887/inputs.zip"
RUN = ROOT / "runs/stage4-dry/6d74c666248a4cf49790c4a63e40398b/results"


def rows(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def money(x):
    return x.quantize(D(".01"), rounding=ROUND_HALF_UP)


def inputs():
    with DATA.open("rb") as f:
        assert (
            hashlib.file_digest(f, "sha256").hexdigest()
            == "0ed2d44c5b593a7fd9c27af4c966030799f22fe929174d19d6adc6c05098fbd1"
        )
    manifest = (RUN / "completed.json").read_bytes()
    assert (
        hashlib.sha256(manifest).hexdigest()
        == "adaa87d5c6f980edfc877f143f5c4c782d2b294ed9d28986ab4a274b8c258332"
    )
    for name, h in json.loads(manifest)["files"].items():
        assert hashlib.sha256((RUN / name).read_bytes()).hexdigest() == h
    with ZipFile(DATA) as z:
        tri = pd.read_csv(
            z.open("raw/nifty50_tri.csv"), index_col="Date", parse_dates=True
        ).TotalReturnsIndex
        assert len(tri) == 1734 and tri.index.max().year == 2021
        bars = pd.read_parquet(io.BytesIO(z.read("processed/bars.parquet")))
        actions = pd.read_parquet(
            io.BytesIO(z.read("processed/corporate_actions.parquet"))
        )
    # Work backwards to restore historical closing prices in each day's share units.
    marks = {}
    for symbol, group in bars.groupby("symbol"):
        splits = actions[(actions.type == "split") & (actions.symbol == symbol)]
        events = list(splits.itertuples())
        for row in group.itertuples():
            price = D(str(row.close))
            for split in events:
                if split.ex_date > row.date:
                    price *= D(str(split.value))
            marks[str(row.date.date()), symbol] = money(price)
    return tri, marks


def group_rows(path, key="date"):
    out = defaultdict(list)
    for row in rows(path):
        out[row[key]].append(row)
    return out


def fees(gross, selling):
    exchange = money(gross * D(".0000297"))
    small = money(gross * D(".000001"))
    return (
        money(gross * D(".001"))
        + exchange
        + 2 * small
        + money((exchange + 2 * small) * D(".18"))
        + (D("15.34") if selling else money(gross * D(".00015")))
    )


def check_book(path, marks, factor, tri):
    ledger = group_rows(path / "ledger.csv")
    splits = group_rows(path / "splits.csv")
    claims = group_rows(path / "rights.csv")
    fifo = group_rows(path / "fifo.csv", "sold")
    cash, pending = D(500000), D(0)
    held = Counter()
    inventory = defaultdict(list)
    daily = rows(path / "daily.csv")
    assert [d["date"][:10] for d in daily] == list(tri.index[252:].strftime("%Y-%m-%d"))
    for d in daily:
        t = d["date"]
        cash += pending
        pending = D(0)
        for s in splits[t]:
            symbol = s["symbol"]
            assert held[symbol] == int(s["before"])
            held[symbol] = int(held[symbol] * D(s["ratio"]) + D("1e-10"))
            assert held[symbol] == int(s["after"])
            for lot in inventory[symbol]:
                lot[1] *= Fraction(held[symbol], int(s["before"]))
        charged = D(0)
        for e in ledger[t]:
            qty = int(e["qty"])
            sym = e["symbol"]
            gross = money(D(e["price"]) * qty)
            assert gross == D(e["gross"])
            side = e["side"]
            if side == "dividend":
                assert held[sym] == qty
                flow = gross
            else:
                selling = side != "buy"
                cost = factor * fees(gross, selling)
                charged += cost
                flow = (gross if selling else -gross) - cost
                if side == "buy":
                    inventory[sym].append([t, Fraction(qty), -flow])
                if side == "sell":
                    lots = [l for l in fifo[t] if l["symbol"] == sym]
                    remaining = Fraction(qty)
                    for row in lots:
                        opened, units, basis = inventory[sym][0]
                        used = min(remaining, units)
                        fraction = used / units
                        debit = money(basis * fraction.numerator / fraction.denominator)
                        assert opened == row["opened"] and abs(
                            Fraction(row["qty"]) - used
                        ) < Fraction(1, 10**18)
                        assert debit == D(row["basis"]), (sym, t, debit, row)
                        remaining -= used
                        if used == units:
                            inventory[sym].pop(0)
                        else:
                            inventory[sym][0] = [opened, units - used, basis - debit]
                    assert not remaining
                    assert abs(sum(D(l["qty"]) for l in lots) - qty) < D("1e-18")
                    assert sum(D(l["proceeds"]) for l in lots) == flow
                    assert all(
                        D(l["proceeds"]) - D(l["basis"]) == D(l["pnl"]) for l in lots
                    )
                if side != "rights_sale":
                    held[sym] += -qty if selling else qty
            assert flow == D(e["net_cash_flow"])
            if side in ("sell", "rights_sale") and flow > 0:
                pending += flow
            else:
                cash += flow
            assert cash >= 0
        assert (
            charged == D(d["fees"])
            and cash == D(d["cash"])
            and pending == D(d["unsettled"])
        )
        assert min(held.values(), default=0) >= 0 and dict(+held) == json.loads(
            d["positions"]
        )
        rights = sum(D(c["value"]) for c in claims[t])
        equity = sum(q * marks[t[:10], s] for s, q in held.items() if q)
        assert cash + pending + equity + rights == D(d["nav"])
    print(path.parent.name, path.name, len(daily), "daily balances checked")
    return np.array([float(d["nav"]) for d in daily if d["date"][:10] >= "2016-12-30"])


def statistics(nav, tri, report):
    x = np.diff(nav) / nav[:-1]
    y = np.diff(tri) / tri[:-1]

    def sr(v):
        return np.mean(v, axis=-1) * np.sqrt(252) / np.std(v, axis=-1, ddof=1)

    assert len(x) == len(y) == 1239
    np.testing.assert_allclose(
        [nav[-1] / nav[0] - 1, sr(x), sr(x) - sr(y)],
        [report["net"]["total_return"], report["net"]["sharpe"], report["gap"]],
        rtol=0,
        atol=1e-12,
    )
    rng = np.random.default_rng(42)
    gaps = []
    for _ in range(100):
        starts = rng.integers(len(x), size=(100, 124))
        indices = np.stack([(starts + j) % len(x) for j in range(10)], axis=2).reshape(
            100, -1
        )[:, : len(x)]
        gaps.extend(sr(x[indices]) - sr(y[indices]))
    gap = sr(x) - sr(y)
    p = (1 + sum(g >= 2 * gap for g in gaps)) / 10001
    np.testing.assert_allclose(
        np.percentile(gaps, [2.5, 97.5]),
        report["bootstrap"]["gap_ci"],
        rtol=0,
        atol=1e-12,
    )
    assert p == report["bootstrap"]["p"]
    print("Sharpe", sr(x), "gap", gap, "p", p)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    tri, marks = inputs()
    reports = json.loads((RUN / "summary.json").read_bytes())["roles"]
    for role, report in reports.items():
        for factor, name in enumerate(("gross", "net", "stress")):
            nav = check_book(RUN / role / name, marks, factor, tri)
            if name == "net":
                statistics(nav, tri.loc["2016-12-30":].values, report)
