"""Static baskets in isolated stores. No implicit benchmark diagnostics."""

import json
import math
import tomllib
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from quant.config import DEFAULT_EVENTS_FILE, REPO_ROOT
from quant.data.portal import DataPortal
from quant.data.quality import load_reviewed_events, run_quality_checks
from quant.data.store import ParquetStore
from quant.engine.broker import Order, Rejection, Settings
from quant.engine.costs import Charges, CostModel
from quant.engine.experiment import Basket, write_csv
from quant.engine.portfolio import Daily, Disposal, Entry, Split
from quant.metrics.analysis import ScaledFees, trade_stats
from quant.metrics.benchmark import (
    align,
    benchmark_info,
    buy_and_hold,
)
from quant.metrics.performance import (
    confidence,
    deflated_sharpe,
    divide,
    hurdle,
    monthly,
    performance,
    relative,
)
from quant.metrics.report import render
from quant.tax import estimate, load_policy

from .engine import run_backtest


def experiment(config: Path, root: Path, output: Path | None, *, rights=False):
    cfg = tomllib.loads(config.read_text(encoding="utf8"))
    try:
        report = cfg.pop("report", {})
        options = cfg.pop("settings", {})
        blocked = frozenset(
            (pd.Timestamp(r["date"]), r["symbol"]) for r in options.pop("blocked", [])
        )
        settings = Settings(**options, blocked=blocked)
        name = cfg.pop("strategy", None)
        universe = cfg.pop("universe", None)
        weights = cfg.pop("weights", {}) if name else cfg.pop("weights")
        start, end = cfg.pop("start"), cfg.pop("end")
        costs = (
            CostModel.load(config.parent / cfg.pop("costs"))
            if "costs" in cfg
            else CostModel.load()
        )
        if cfg or not isinstance(weights, dict):
            raise ValueError(f"Invalid weights or unknown keys: {list(cfg)}")
    except (TypeError, KeyError) as exc:
        raise ValueError(f"Invalid experiment: {exc}") from exc
    if name:
        raise ValueError(
            "Named PIT experiments are sealed. Use the bounded M5.1 validation runner."
        )
    if universe:
        raise ValueError("Static baskets cannot use PIT configuration")
    store = ParquetStore(root)
    quality = run_quality_checks(
        store, reviewed_events=load_reviewed_events(DEFAULT_EVENTS_FILE)
    )
    status = quality.status
    if status == "fail":
        raise ValueError("Data validation failed. Run quant data check for details.")
    for check in quality.checks:
        if check.status == "warn":
            print(f"Warning: {check.summary}")
    strategy = Basket(weights)
    if rights:
        raise ValueError("Rights replay requires a verified PIT snapshot")
    result = run_backtest(store, strategy, settings, start=start, end=end, costs=costs)
    out = output or REPO_ROOT / "runs" / (
        config.stem + "-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    )
    destination = out
    if destination.exists():
        raise ValueError(f"Output already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        out = Path(staging) / "run"
        out.mkdir(parents=True, exist_ok=False)
        for filename, kind, rows in [
            ("daily", Daily, result.daily),
            ("orders", Order, result.orders),
            ("ledger", Entry, result.ledger),
            ("orders_rejected", Rejection, result.rejected),
            ("fifo", Disposal, result.closed),
            ("splits", Split, result.splits),
        ]:
            write_csv(out / f"{filename}.csv", kind, rows)
        metadata = {
            "survivorship_bias": True,
            "strategy": name,
            "universe": None,
            "weights": weights,
            "settings": asdict(settings),
            "cost_periods": costs.periods,
            "start": start,
            "end": end,
            "quality": status,
            "report": report,
        }
        (out / "run.json").write_text(
            json.dumps(metadata, default=str, indent=2), encoding="utf8"
        )

        publish(
            out,
            store,
            result,
            report,
            config.parent,
            settings,
            costs,
            strategy,
            start,
            end,
        )
        out.rename(destination)
    out = destination
    print(f"Report: {out / 'report.html'}")
    print("Static basket, survivorship bias applies. NAV is pre-tax.")
    print(
        f"{len(result.daily)} sessions, {len(result.rejected)} rejected quantities, final NAV INR {result.daily[-1].nav}"
    )
    print(f"Output: {out}")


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
        from quant.stage4.audit import read_levels

        if source.resolve().is_relative_to(
            (REPO_ROOT / "data").resolve()
        ) or source.resolve().is_relative_to(
            (REPO_ROOT / "configs/benchmarks").resolve()
        ):
            raise ValueError("Shared benchmarks are sealed")
        levels, _ = read_levels(source, dates, standalone=True)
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
        )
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
        "reference": None,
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
    nav.to_csv(out / "nav.csv")
    (out / "summary.json").write_text(
        json.dumps(stats, indent=2, allow_nan=False), encoding="utf8"
    )
    render(out)
