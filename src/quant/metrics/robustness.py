"""Aggregate the registered M5 paths without fitting or ranking variants."""

import json
from hashlib import sha256

import numpy as np
import pandas as pd

from quant.metrics.performance import deflated_sharpe, performance
from quant.walkforward import annual_sharpe, decision, folds, wealth


def score(daily, reference, labels):
    if not daily.index.as_unit("ns").equals(reference.index.as_unit("ns")):
        raise ValueError("Unexpected scenario dates")
    if not np.isfinite(daily.values).all() or (daily.net <= 0).any():
        raise ValueError("Invalid scenario path")
    # Only baseline benchmark returns enter a variant. Compute its own trailing
    # exposure mix and keep scenario costs separate from archived gross/stress.
    daily = daily.copy()
    daily["benchmark"] = reference.benchmark
    daily["gross"] = daily["stress"] = daily.net
    annual = []
    parts = list(folds(daily))
    for part in parts:
        annual.append(
            {
                "year": part.index[0].year,
                "sessions": len(part),
                "mix_weight": part.weight.iloc[0],
                "net": (1 + part.net).prod() - 1,
                "tri": (1 + part.benchmark).prod() - 1,
                "mix": (1 + part.mix).prod() - 1,
                "sharpe": annual_sharpe(part.net),
                "tri_sharpe": annual_sharpe(part.benchmark),
            }
        )
    r = pd.concat(parts)
    base = daily.index[daily.index.get_loc(r.index[0]) - 1]
    nav = wealth(r[["net", "benchmark", "mix"]], base)
    m = performance(nav.net, 0)
    sr = annual_sharpe(r.benchmark)
    wins = sum(int(a["sharpe"] > a["tri_sharpe"]) for a in annual)
    regime = []
    for name, g in r.groupby(labels.loc[r.index]):
        regime.append(
            {
                "regime": name,
                "sessions": len(g),
                "return": (1 + g.net).prod() - 1,
                "tri": (1 + g.benchmark).prod() - 1,
                "sharpe": annual_sharpe(g.net),
                "tri_sharpe": annual_sharpe(g.benchmark),
                "gap": annual_sharpe(g.net) - annual_sharpe(g.benchmark),
            }
        )
    test = daily.loc[r.index]
    years = (r.index[-1] - base).days / 365.25
    stats = {
        "return": m["total_return"],
        "tri": nav.benchmark.iloc[-1] - 1,
        "mix": nav.mix.iloc[-1] - 1,
        "sharpe": m["sharpe"],
        "gap": m["sharpe"] - sr,
        "wins": wins,
        "stage3": decision(m["sharpe"], sr, wins),
        "regime_wins": sum(int(g["gap"] > 0) for g in regime),
        "drawdown": m["max_drawdown"],
        "exposure": test.exposure.mean(),
        "turnover": (daily.turnover / daily.net.shift()).loc[r.index].sum() / years,
        "fees": test.fees.sum(),
        "slippage": test.slippage.sum(),
        "fills": test.fills.sum(),
        "rejections": test.rejections.sum(),
    }
    return stats, annual, regime, nav.net


def summarize(output, frames, labels, cases):
    trials = {
        f"EXP-{i:03}": annual_sharpe(frame.net.pct_change().loc["2017":])
        for i, frame in frames.items()
    }
    rows, annual, regimes = [], [], []
    baselines = {}
    digests = {}
    for case in cases:
        key = f"{case.experiment:03}-{case.name}"
        path = output / f"{key}.csv"
        digests[path.name] = sha256(path.read_bytes()).hexdigest()
        daily = pd.read_csv(
            path, parse_dates=["date"], index_col="date", float_precision="round_trip"
        )
        frozen = frames[case.experiment]
        ref = {"baseline": "net", "0x": "gross", "2x": "stress"}.get(case.name)
        if ref:
            np.testing.assert_array_equal(daily.net, frozen[ref])
        stats, years, groups, net = score(daily, frozen, labels)
        meta = {
            "experiment": case.experiment,
            "scenario": case.name,
            "group": case.group,
        }
        rows.append(meta | stats)
        annual.extend(meta | r for r in years)
        regimes.extend(meta | r for r in groups)
        if case.group == "baseline":
            baselines[case.experiment] = net
        elif case.group == "parameter":
            trials[key] = stats["sharpe"]
    stats = pd.DataFrame(rows)
    byregime = pd.DataFrame(regimes)
    stats.to_csv(output / "summary.csv", index=False)
    pd.DataFrame(annual).to_csv(output / "folds.csv", index=False)
    byregime.to_csv(output / "regimes.csv", index=False)
    evidence = {
        "daily_sha256": digests,
        "trial_sharpes": trials,
        "deflated_sharpe": {
            str(i): deflated_sharpe(n, 0, list(trials.values()))
            for i, n in baselines.items()
        },
    }
    (output / "evidence.json").write_text(
        json.dumps(evidence, indent=2, allow_nan=False)
    )
    return stats, byregime
