"""Registered M5 one-factor robustness grid. Never selects a replacement rule."""

import argparse
import json
import tomllib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from functools import cache
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

from quant.config import REPO_ROOT
from quant.engine import run_backtest
from quant.metrics.analysis import ScaledFees
from quant.strategies import _defensive_weights
from quant.walkforward import (
    CONFIG,
    frozen_inputs,
    load_inputs,
)


@dataclass(frozen=True)
class Retention:
    lookback: int = 126
    slots: int = 10
    rank: int = 15
    cap: float = 0.15

    def on_bar(self, ctx):
        if not ctx.is_rebalance_bar():
            return None
        n = self.lookback + 1
        panel = ctx.closes(n).dropna(axis=1).sort_index(axis=1)
        if len(panel) < n:
            return {}
        returns = panel.pct_change(fill_method=None).iloc[1:]
        return _defensive_weights(
            "retain_positions",
            panel,
            returns,
            ctx.held,
            slots=self.slots,
            rank=self.rank,
            cap=self.cap,
        )


@dataclass(frozen=True)
class Scenario:
    experiment: int
    band: float
    interval: int
    name: str = "baseline"
    group: str = "baseline"
    signal: Retention = Retention()
    fees: int = 1
    spread: int = 1
    impact: int = 1
    adv_days: int = 20
    participation: float = 0.01
    buffer: float = 0.005


def scenarios(i):
    if i not in (11, 12):
        raise ValueError("Only EXP-011 and EXP-012 are registered")
    settings = tomllib.loads((CONFIG / f"exp-{i:03}.toml").read_text())["settings"]
    base = Scenario(
        i,
        settings.get("rebalance_band", 0),
        settings["rebalance_every"],
        adv_days=settings["adv_days"],
        participation=settings["participation"],
        buffer=settings["buffer"],
    )
    grid = [base]
    axes = {
        "lookback": (101, 151),
        "slots": (8, 12),
        "rank": (12, 18),
        "cap": (0.12, 0.18),
        "interval": (17, 25),
    }
    if base.band:
        axes["band"] = (0.016, 0.024)
    for key, values in axes.items():
        for value in values:
            change = {key: value}
            if key in asdict(base.signal):
                change = {"signal": replace(base.signal, **change)}
            grid.append(
                replace(base, group="parameter", name=f"{key}_{value}", **change)
            )
    for factor in (0, 2, 3):
        grid.append(
            replace(
                base,
                name=f"{factor}x",
                group="cost",
                fees=factor,
                spread=factor,
                impact=factor,
            )
        )
    for name, changes in [
        ("fees", {"fees": 2}),
        ("spread", {"spread": 2}),
        ("impact", {"impact": 2}),
        ("slippage", {"spread": 2, "impact": 2}),
    ]:
        grid.append(replace(base, name=f"{name}_2x", group="cost", **changes))
    for key, values in {
        "adv_days": (16, 24),
        "participation": (0.008, 0.012),
        "buffer": (0.004, 0.006),
    }.items():
        for value in values:
            grid.append(
                replace(base, name=f"{key}_{value}", group="execution", **{key: value})
            )
    return grid


def regimes(levels):
    # Prior-close classification, including the 2015 warm-up in the peak.
    ratio = (levels / levels.cummax()).shift()
    return pd.Series(
        np.select(
            [ratio < 0.90, ratio <= 0.95], ["bear", "correction"], default="near_peak"
        ),
        index=levels.index,
    )


@cache
def inputs():
    manifest, store, rights, frames = load_inputs()
    dates = pd.DatetimeIndex(store.read("calendar").date)
    tri = pd.read_csv(
        store.raw_dir / "nifty50_tri.csv",
        nrows=len(dates),
        parse_dates=["Date"],
        index_col="Date",
    ).TotalReturnsIndex
    if not tri.index.as_unit("ns").equals(dates.as_unit("ns")):
        raise ValueError("Development TRI dates differ")
    locked = {i: frozen_inputs(i, store, rights) for i in (11, 12)}
    return manifest, store, rights, frames, locked, regimes(tri)


def execution_settings(original, case):
    return replace(
        original,
        rebalance_every=case.interval,
        rebalance_band=case.band,
        adv_days=case.adv_days,
        participation=case.participation,
        buffer=case.buffer,
        spread_bps=original.spread_bps * case.spread,
        impact_bps=original.impact_bps * case.impact,
    )


def simulate(case):
    _, store, rights, frames, locked, _ = inputs()
    cfg, original, costs = locked[case.experiment]
    settings = execution_settings(original, case)
    result = run_backtest(
        store,
        case.signal,
        settings,
        start=cfg["start"],
        end=cfg["end"],
        costs=ScaledFees(costs, case.fees),
        rights=rights,
    )
    daily = pd.DataFrame(
        [
            {
                "date": d.date,
                "net": float(d.nav),
                "exposure": float(d.exposure),
                "turnover": float(d.turnover),
                "fees": float(d.fees),
                "slippage": float(d.slippage),
            }
            for d in result.daily
        ]
    ).set_index("date")
    frozen = frames[case.experiment]
    if not daily.index.as_unit("ns").equals(frozen.index.as_unit("ns")):
        raise ValueError("Replay dates changed")
    ref = {"baseline": "net", "0x": "gross", "2x": "stress"}.get(case.name)
    if ref:
        np.testing.assert_array_equal(daily.net, frozen[ref])
    if case.name == "baseline":
        np.testing.assert_array_equal(daily.exposure, frozen.exposure)
    daily["fills"] = (
        pd.Series([e.date for e in result.ledger if e.side != "dividend"])
        .value_counts()
        .reindex(daily.index, fill_value=0)
    )
    daily["rejections"] = (
        pd.Series([e.date for e in result.rejected])
        .value_counts()
        .reindex(daily.index, fill_value=0)
    )
    # Audit ex-date ownership independently of end-of-day transactions.
    exceptions = pd.read_csv(store.root / "exceptions.csv", parse_dates=["date"])
    holdings = {d.date: d.positions for d in result.daily}
    audit = []
    for event in exceptions.itertuples():
        if event.date <= daily.index[0]:
            continue
        previous = daily.index[daily.index.get_loc(event.date) - 1]
        quantity = holdings[previous].get(event.symbol, 0)
        if quantity:
            statuses = [
                x.status
                for x in result.rights
                if x.parent == event.symbol and x.date == event.date
            ]
            audit.append(
                {
                    "experiment": case.experiment,
                    "scenario": case.name,
                    "date": event.date,
                    "symbol": event.symbol,
                    "quantity": quantity,
                    "policy": ",".join(statuses) or "unmodelled",
                }
            )
    return daily, audit


def execute(output, workers):
    output.mkdir(parents=True, exist_ok=False)
    original, _, _, frames, _, labels = inputs()
    manifest = original.copy()
    audit = []
    cases = [case for i in (11, 12) for case in scenarios(i)]
    manifest["grid"] = [asdict(c) for c in cases]
    manifest["source_sha256"] = {
        p.relative_to(REPO_ROOT).as_posix(): sha256(p.read_bytes()).hexdigest()
        for p in sorted((REPO_ROOT / "src/quant").rglob("*.py"))
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [(case, pool.submit(simulate, case)) for case in cases]
        errors = []
        for case, job in jobs:
            name = f"{case.experiment:03}-{case.name}"
            try:
                daily, events = job.result()
                audit.extend(events)
            except ValueError as exc:
                errors.append((name, str(exc)))
                print(name, exc, flush=True)
                continue
            daily.to_csv(output / f"{name}.csv")
            print(
                name,
                "verified" if case.name in ("baseline", "0x", "2x") else "complete",
                flush=True,
            )
        if errors:
            raise ValueError(f"Incomplete grid: {errors}")
    pd.DataFrame(audit).to_csv(output / "events.csv", index=False)
    from quant.metrics.robustness import summarize

    summarize(output, frames, labels, cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    execute(args.output, args.workers)
