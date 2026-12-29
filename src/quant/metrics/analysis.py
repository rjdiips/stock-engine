"""Build the run's canonical output tables before rendering any HTML."""

import json
import math
from dataclasses import asdict, replace

import numpy as np
import pandas as pd

from quant.data.portal import DataPortal
from quant.engine import run_backtest
from quant.engine.costs import Charges
from quant.tax import estimate, load_policy

from .benchmark import align, benchmark_info, buy_and_hold, official_baseline, read_tri
from .performance import (
    confidence,
    deflated_sharpe,
    divide,
    hurdle,
    monthly,
    performance,
    relative,
)
from .report import render


class ScaledFees:
    def __init__(self, costs, factor):
        self.costs = costs
        self.factor = factor

    def charges(self, *args, **kwargs):
        base = self.costs.charges(*args, **kwargs)
        return Charges(**{k: v * self.factor for k, v in vars(base).items()})


def trade_stats(out, result, benchmark):
    rows = []
    for x in result.closed:
        excess = float(x.pnl / x.basis) - (
            benchmark.loc[x.sold] / benchmark.loc[x.opened] - 1
        )
        rows.append({**asdict(x), "excess": float(excess)})
    pd.DataFrame(
        rows,
        columns=[
            "symbol",
            "opened",
            "sold",
            "qty",
            "basis",
            "proceeds",
            "pnl",
            "stt",
            "excess",
        ],
    ).to_csv(out / "trades.csv", index=False)
    if not rows:
        return {"count": 0}
    pnl = np.array([float(x.pnl) for x in result.closed])
    gains, losses = pnl[pnl > 0], -pnl[pnl < 0]
    ex = sorted(r["excess"] for r in rows)
    trim = len(ex) // 10
    by_symbol = pd.Series(pnl).groupby([x.symbol for x in result.closed]).sum()
    best = by_symbol.idxmax()
    return {
        "count": len(rows),
        "hit_rate": float(len(gains) / len(rows)),
        "payoff": divide(gains.mean(), losses.mean())
        if gains.size and losses.size
        else None,
        "profit_factor": divide(gains.sum(), losses.sum()),
        "mean_excess": float(np.mean(ex)),
        "median_excess": float(np.median(ex)),
        "trimmed_excess": float(np.mean(ex[trim : len(ex) - trim])),
        "best_symbol": str(best),
        "best_symbol_share": divide(by_symbol.max(), pnl.sum()),
        "top_trade_share": divide(pnl.max(), pnl.sum()),
        "excluding_top": {
            str(k): float(np.sort(pnl)[:-k].sum()) for k in (1, 5, 10) if k < len(rows)
        },
    }


def publish(
    out,
    store,
    result,
    options,
    folder,
    settings,
    costs,
    strategy,
    start,
    end,
    *,
    rights=None,
):
    if not isinstance(options, dict) or set(options) - {
        "tri",
        "risk_free",
        "trial_sharpes",
    }:
        raise ValueError("Expected tri, risk_free or trial_sharpes in [report]")
    rf = options.get("risk_free", 0.0)
    trials = options.get("trial_sharpes", [])
    if (
        not isinstance(trials, list)
        or any(
            type(x) not in (int, float) or not math.isfinite(x) for x in [rf, *trials]
        )
        or rf <= -1
    ):
        raise ValueError("Invalid risk-free rate or Sharpe history")
    days = result.daily
    dates = pd.DatetimeIndex([d.date for d in days], name="date")
    nav = pd.DataFrame(index=dates)
    for field in ("nav", "exposure", "turnover", "fees", "slippage"):
        nav["net" if field == "nav" else field] = [
            float(getattr(d, field)) for d in days
        ]
    capital = nav.net.iloc[0]
    nav["turnover_rate"] = nav.turnover / nav.net.shift(fill_value=capital)
    cached = store.raw_dir / "nifty50_tri.csv"
    if "tri" in options or cached.exists():
        source = folder / options["tri"] if "tri" in options else cached
        levels = read_tri(source, dates)
        label = "NIFTY 50 TRI"
    else:
        levels = align(DataPortal(store).index_close_panel("NIFTY50")["NIFTY50"], dates)
        label = "NIFTY 50 price index"
    nav["benchmark"] = buy_and_hold(levels, capital)
    tracking = float(
        (nav.benchmark / capital - levels / levels.iloc[0]).abs().max() * 10000
    )
    exposure = float(nav.exposure.mean())
    nav["blend"] = (
        capital
        * (1 + levels.pct_change() * exposure + hurdle(rf) * (1 - exposure))
        .fillna(1)
        .cumprod()
    )
    for name, factor in [("gross", 0), ("stress", 2)]:
        cfg = replace(
            settings,
            spread_bps=settings.spread_bps * factor,
            impact_bps=settings.impact_bps * factor,
        )
        run = run_backtest(
            store,
            strategy,
            cfg,
            start=start,
            end=end,
            costs=ScaledFees(costs, factor),
            rights=rights,
        )
        if rights is not None:
            from quant.engine.experiment import write_csv
            from quant.engine.rights import Claim

            write_csv(out / f"rights_{name}.csv", Claim, run.rights)
        nav[name] = [float(d.nav) for d in run.daily]
    policy = load_policy()
    tax = estimate(result.closed, policy)
    nav["post_tax"] = nav.net
    for year in tax:
        cutoff = min(dates[-1], pd.Timestamp(year["fy"] + 1, 3, 31))
        session = dates[dates <= cutoff][-1]
        nav.loc[session:, "post_tax"] -= year["tax"]
    nav["drawdown"] = nav.net / nav.net.cummax() - 1
    returns = nav.net.pct_change().rolling(252)
    nav["rolling_sharpe"] = (
        (returns.mean() - hurdle(rf))
        * np.sqrt(252)
        / returns.std().where(returns.std() > 1e-14)
    )
    names = ["net", "gross", "stress", "post_tax", "benchmark", "blend"]
    metrics = {k: performance(nav[k], rf) for k in names}
    years = (dates[-1] - dates[0]).days / 365.25
    breakdown = {
        key: float(sum(getattr(x.fees, key) for x in result.ledger))
        for key in vars(Charges())
    }
    ratios = [o.qty / o.adv for o in result.orders if o.adv > 0]
    stats = {
        "schema_version": 1,
        "weights": getattr(strategy, "weights", {}),
        "strategy": getattr(strategy, "name", None),
        "rebalance_every": settings.rebalance_every,
        "first": str(dates[0].date()),
        "last": str(dates[-1].date()),
        "sessions": len(days),
        "capital": float(capital),
        "final": float(nav.net.iloc[-1]),
        "metrics": metrics,
        "benchmark": label,
        "tracking_error_bps": tracking,
        "reference": official_baseline(),
        "risk_free": rf,
        "comparisons": {
            k: relative(nav.net, nav[k], rf) for k in ["benchmark", "blend"]
        },
        "monthly": monthly(nav.net),
        "confidence": confidence(nav.net, rf),
        "trial_count": len(trials),
        "deflated_sharpe": deflated_sharpe(nav.net, rf, trials),
        "tax": tax,
        "tax_policy": {key: float(value) for key, value in policy.items()},
        "benchmark_info": benchmark_info(levels),
        "annual_turnover": divide(nav.turnover_rate.sum(), years),
        "avg_exposure": exposure,
        "max_exposure": float(nav.exposure.max()),
        "fees": breakdown,
        "slippage": round(float(nav.slippage.sum()), 2),
        "cost_drag": metrics["gross"]["total_return"] - metrics["net"]["total_return"],
        "rejected": len(result.rejected),
        "capacity": capital * settings.participation / max(ratios) if ratios else None,
        "trades": trade_stats(out, result, nav.benchmark),
    }
    if rights is not None:
        stats["rights"] = {
            "net_proceeds": float(sum(x.proceeds for x in result.rights)),
            "lapsed_tranches": sum(x.status == "lapse" for x in result.rights),
        }
    nav.to_csv(out / "nav.csv")
    (out / "summary.json").write_text(
        json.dumps(stats, indent=2, allow_nan=False), encoding="utf8"
    )
    render(out)
