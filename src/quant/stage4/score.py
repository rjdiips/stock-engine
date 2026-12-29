"""Score only the registered evaluation slice of continuous books."""

import numpy as np
import pandas as pd

from quant.metrics.performance import performance
from quant.metrics.significance import paired_blocks
from quant.registration import classify_primary
from quant.robustness import regimes
from quant.walkforward import annual_sharpe


def scored_paths(frame, first, last):
    dates = frame.index
    cols = ["gross", "net", "stress", "tri"]
    before = dates[dates.year < first]
    if (
        before.empty
        or before[-1].year != first - 1
        or dates[-1].year != last
        or not dates.is_monotonic_increasing
        or not dates.is_unique
        or not np.isfinite(frame[cols + ["exposure"]]).all().all()
        or (frame[cols] <= 0).any().any()
    ):
        raise ValueError("Incomplete or invalid scoring window")
    anchor = before[-1]
    raw = frame.loc[anchor:, cols]
    nav = raw / raw.iloc[0]
    returns = raw.tri.pct_change(fill_method=None).iloc[1:]
    weights = {}
    for year in range(first, last + 1):
        previous = frame.exposure.loc[str(year - 2) : str(year - 1)]
        if previous.empty or year not in dates.year:
            raise ValueError("Missing prior exposure or annual fold")
        weights[year] = float(previous.mean())
    mix = returns * returns.index.year.map(weights)
    nav["mix"] = (1 + mix).cumprod().reindex(nav.index, fill_value=1.0)
    return nav, weights


def verdict(primary):
    net = primary["net"]
    benchmark = primary["tri"]["sharpe"]
    if net["sharpe"] is None or benchmark is None:
        return "invalid"
    return classify_primary(
        net["total_return"], net["sharpe"], net["sharpe"] - benchmark
    )


def trade_diagnostics(book, base, prices, sessions):
    days = [d for d in book.daily if d.date > base]
    entries = [e for e in book.ledger if e.date > base]
    sold = [float(e.pnl) for e in book.closed if e.sold > base]
    maximum = 0.0
    cash = []
    for d in days:
        cash.append(float(d.cash / d.nav))
        for symbol, qty in d.positions.items():
            maximum = max(maximum, float(prices[d.date][symbol] * qty / d.nav))
    orders = {(e.date, e.symbol, e.side): e for e in book.orders}
    adjustments = {(s.date, s.symbol): float(s.ratio) for s in book.splits}
    participation = []
    for e in entries:
        if e.side in ("buy", "sell"):
            previous = sessions[sessions.get_loc(e.date) - 1]
            order = orders[previous, e.symbol, e.side]
            adv = order.adv * adjustments.get((e.date, e.symbol), 1)
            participation.append(e.qty / adv)
    rejections = {}
    for e in book.rejected:
        if e.date > base:
            rejections[e.reason] = rejections.get(e.reason, 0) + 1
    claims = [q for q in book.rights if q.date > base]
    return {
        "equity_fills": len(participation),
        "max_equity_participation": max(participation, default=0),
        "turnover_inr": float(sum(d.turnover for d in days)),
        "fees": float(sum(d.fees for d in days)),
        "slippage": float(sum(d.slippage for d in days)),
        "mean_settled_cash_weight": float(np.mean(cash)),
        "final_cash": float(days[-1].cash),
        "final_unsettled": float(days[-1].unsettled),
        "peak_single_name_weight": maximum,
        "closed_lots": len(sold),
        "closed_ex_best": sum(sold) - max(sold) if sold else None,
        "rejected": rejections,
        "rights_sales": sum(q.status == "sold" for q in claims),
        "rights_lapses": sum(q.status == "lapse" for q in claims),
        "rights_proceeds": float(sum(q.proceeds for q in claims)),
    }


def score(books, tri, window, prices, out):
    net = books["net"]
    dates = pd.DatetimeIndex([d.date for d in net.daily])
    frame = pd.DataFrame(
        {k: [float(d.nav) for d in book.daily] for k, book in books.items()},
        index=dates,
    )
    frame["exposure"] = [float(d.exposure) for d in net.daily]
    frame["tri"] = tri.loc[dates]
    nav, weights = scored_paths(frame, window.first, window.last)
    if nav.index[0] != pd.Timestamp(window.anchor):
        raise ValueError("Wrong base session")
    stats = {k: performance(nav[k], 0) for k in nav}
    daily = nav.pct_change(fill_method=None).iloc[1:]
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    stats["bootstrap"] = paired_blocks(
        daily.net, daily.tri, years, block=10, draws=10000, seed=42
    )
    stats["annual"] = {
        str(year): {"mix_weight": weights[year], **((part + 1).prod() - 1).to_dict()}
        for year, part in daily.groupby(daily.index.year)
    }
    daily["regime"] = regimes(tri).loc[daily.index]
    stats["regimes"] = {
        key: {
            "sessions": len(part),
            "net": float((1 + part.net).prod() - 1),
            "tri": float((1 + part.tri).prod() - 1),
            "net_sharpe": annual_sharpe(part.net),
            "tri_sharpe": annual_sharpe(part.tri),
        }
        for key, part in daily.groupby("regime")
    }
    trough = (nav.net / nav.net.cummax()).idxmin()
    peak = nav.net.loc[:trough].max()
    recovery = nav.index[(nav.index >= trough) & (nav.net >= peak)]
    stats["trough"] = str(trough.date())
    stats["recovery"] = str(recovery[0].date()) if len(recovery) else None
    stats["recovery_sessions"] = (
        int(nav.index.get_loc(recovery[0]) - nav.index.get_loc(trough))
        if len(recovery)
        else None
    )
    stats["execution"] = {
        k: trade_diagnostics(book, nav.index[0], prices, tri.index)
        for k, book in books.items()
    }
    stats["annual_turnover"] = (
        sum(
            float(d.turnover) / frame.net.iloc[j - 1]
            for j, d in enumerate(net.daily)
            if d.date > nav.index[0]
        )
        / years
    )
    stats["mean_exposure"] = float(frame.exposure.loc[daily.index].mean())
    if stats["net"]["sharpe"] is None or stats["tri"]["sharpe"] is None:
        raise ValueError("Undefined required Sharpe")
    stats["gap"] = stats["net"]["sharpe"] - stats["tri"]["sharpe"]
    stats["sessions"] = len(daily)
    nav.to_csv(out / "paths.csv", index_label="date")
    daily.to_csv(out / "returns.csv", index_label="date")
    return stats
