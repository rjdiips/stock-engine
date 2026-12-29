"""M5 development-only chronological evaluation of frozen M4 rights runs."""

import json
import tomllib
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from quant.config import REPO_ROOT
from quant.data.pit import PITStore
from quant.engine import CostModel, Settings, run_backtest
from quant.engine.rights import load_rights
from quant.metrics.performance import deflated_sharpe, divide, performance
from quant.metrics.significance import holm, paired_blocks
from quant.strategies import Signal

CONFIG = REPO_ROOT / "configs/experiments"
FAMILY = (4, 7, 8, 9, 10, 11, 12)
CANDIDATES = (10, 11, 12)
YEARS = range(2017, 2022)
POLICY = {
    "first": 2017,
    "last": 2021,
    "train_years": 2,
    "draws": 10000,
    "block": 10,
    "seed": 42,
}


def archive(i):
    batch = "round2" if i == 4 else "round3" if i < 10 else "rights"
    return REPO_ROOT / f"runs/m4-{batch}-{i:03}"


def validate_protocol():
    manifest = json.loads((CONFIG / "m5.json").read_text())
    if {k: manifest.get(k) for k in POLICY} != POLICY:
        raise ValueError("M5 protocol drift")
    required = {archive(i) / "nav.csv" for i in FAMILY}
    for i in CANDIDATES:
        required.update([CONFIG / f"exp-{i:03}.toml", archive(i) / "run.json"])
    required.add(REPO_ROOT / "configs/costs/nse_delivery.toml")
    if {p.relative_to(REPO_ROOT).as_posix() for p in required} != set(
        manifest["inputs"]
    ):
        raise ValueError("Missing or unexpected research inputs")
    return manifest


def load_inputs():
    manifest = validate_protocol()
    for filename, digest in manifest["inputs"].items():
        if sha256((REPO_ROOT / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Frozen input changed: {filename}")
    store = PITStore(REPO_ROOT / "data/pit_2015_2021")
    snapshot = store.verify()
    dates = pd.DatetimeIndex(store.read("calendar").date)
    if (
        (dates[0], dates[-1])
        != (pd.Timestamp("2015-01-01"), pd.Timestamp("2021-12-31"))
        or not dates.is_monotonic_increasing
        or not dates.is_unique
    ):
        raise ValueError("Unexpected development calendar")
    rights = load_rights(store, REPO_ROOT / "data/raw/equities")
    frames = {}
    for i in FAMILY:
        frame = pd.read_csv(
            archive(i) / "nav.csv",
            index_col="date",
            parse_dates=True,
            float_precision="round_trip",
            usecols=["date", "net", "benchmark", "gross", "stress", "exposure"],
        )
        if (
            not frame.index.as_unit("ns").equals(dates[252:].as_unit("ns"))
            or not np.isfinite(frame.values).all()
        ):
            raise ValueError(f"Unaligned trial {i}")
        if frames and not frame.benchmark.equals(frames[4].benchmark):
            raise ValueError("TRI history differs across trials")
        frames[i] = frame
    manifest["snapshot"] = snapshot
    manifest["rights_archives"] = rights.archives
    return manifest, store, rights, frames


def frozen_inputs(i, store, rights):
    """Verify strategy, execution assumptions and archived rights inputs."""
    cfg = tomllib.loads((CONFIG / f"exp-{i:03}.toml").read_text())
    original = json.loads((archive(i) / "run.json").read_text())
    settings = Settings(**cfg["settings"])
    costs = CostModel.load(CONFIG / cfg["costs"])
    check = {
        "strategy": cfg["strategy"],
        "start": cfg["start"],
        "end": cfg["end"],
        "settings": asdict(settings) | {"blocked": []},
        "cost_periods": costs.periods,
        "universe": store.verify(),
        "rights": {"policy": "listed_next_open_or_lapse_v1", **asdict(rights)},
    }
    if json.loads(json.dumps(check, default=str)) != {k: original[k] for k in check}:
        raise ValueError("M4 settings, snapshot, costs or rights changed")
    return cfg, settings, costs


def replay(i, store, rights, frame):
    """Rebuild carried state from inception with the portal capped at each cutoff."""
    cfg, settings, costs = frozen_inputs(i, store, rights)
    for year in YEARS:
        cutoff = frame.index[frame.index.year == year][-1]
        result = run_backtest(
            store,
            Signal(cfg["strategy"]),
            settings,
            start=cfg["start"],
            end=cutoff,
            costs=costs,
            rights=rights,
        )
        prior = frame.loc[:cutoff]
        if len(result.daily) != len(prior) or any(
            d.date != r.Index
            or float(d.nav) != r.net
            or float(d.exposure) != r.exposure
            for d, r in zip(result.daily, prior.itertuples(), strict=True)
        ):
            raise ValueError(f"Frozen replay diverged for {i} through {cutoff}")
        print(f"EXP-{i:03} through {cutoff.date()} verified", flush=True)


def folds(frame):
    """Continuous returns, with a training-only weight locked for each test year."""
    if (
        not frame.index.is_monotonic_increasing
        or not frame.index.is_unique
        or frame.index[-1].year > 2021
    ):
        raise ValueError("Invalid development dates")
    returns = frame[["gross", "net", "stress", "benchmark"]].pct_change(
        fill_method=None
    )
    for year in YEARS:
        train = frame.loc[str(year - 2) : str(year - 1)]
        test = returns.loc[str(year)].copy()
        if train.empty or test.empty or test.isna().any().any():
            raise ValueError("Incomplete fold")
        test["weight"] = train.exposure.mean()
        test["mix"] = test.benchmark * test.weight
        yield test


def decision(net, benchmark, wins):
    return bool(
        net is not None and benchmark is not None and net > benchmark and wins >= 3
    )


def annual_sharpe(r):
    return divide(r.mean() * np.sqrt(252), r.std())


def wealth(returns, base):
    initial = pd.DataFrame(1.0, index=[base], columns=returns.columns)
    return pd.concat([initial, (1 + returns).cumprod()])


def evaluate(frame, trial_sharpes, regimes):
    rows = []
    parts = list(folds(frame))
    cols = ["gross", "net", "stress", "benchmark", "mix"]
    for year, part in zip(YEARS, parts, strict=True):
        row = {
            "year": year,
            "train_start": year - 2,
            "train_end": year - 1,
            "first": str(part.index[0].date()),
            "last": str(part.index[-1].date()),
            "sessions": len(part),
            "weight": float(part.weight.iloc[0]),
        }
        for col in cols:
            row[col] = float((1 + part[col]).prod() - 1)
            row[col + "_sharpe"] = annual_sharpe(part[col])
        row["win"] = bool(row["net_sharpe"] > row["benchmark_sharpe"])
        rows.append(row)
    test = pd.concat(parts)
    base = frame.index[frame.index.get_loc(test.index[0]) - 1]
    nav = wealth(test[cols], base)
    stats = {k: performance(nav[k], 0) for k in cols}
    years = (nav.index[-1] - base).days / 365.25
    stats.update(
        paired_blocks(
            test.net,
            test.benchmark,
            years,
            **{k: POLICY[k] for k in ("draws", "block", "seed")},
        )
    )
    stats["dsr"] = deflated_sharpe(nav.net, 0, trial_sharpes)
    wins = sum(r["win"] for r in rows)
    stats["wins"] = wins
    stats["pass"] = decision(stats["net"]["sharpe"], stats["benchmark"]["sharpe"], wins)
    stats["gap"] = stats["net"]["sharpe"] - stats["benchmark"]["sharpe"]

    def relative(part):
        return {
            "sessions": len(part),
            "net_sharpe": annual_sharpe(part.net),
            "tri_sharpe": annual_sharpe(part.benchmark),
        }

    stats["omit_year"] = {str(y): relative(test[test.index.year != y]) for y in YEARS}
    test["regime"] = regimes.loc[test.index]
    stats["regimes"] = {k: relative(part) for k, part in test.groupby("regime")}
    return stats, rows, test, nav


def run(output):
    if output.exists():
        raise ValueError(f"Output exists: {output}")
    manifest, store, rights, frames = load_inputs()
    dates = pd.DatetimeIndex(store.read("calendar").date)
    # Do not invoke the full-history benchmark report or its 2025 cross-check.
    tri = pd.read_csv(
        store.raw_dir / "nifty50_tri.csv",
        nrows=len(dates),
        parse_dates=["Date"],
        index_col="Date",
    ).TotalReturnsIndex
    if not tri.index.as_unit("ns").equals(dates.as_unit("ns")):
        raise ValueError("Misaligned development TRI")
    prior_dd = (1 - tri / tri.cummax()).shift()
    regimes = pd.Series(
        np.select(
            [prior_dd > 0.10, prior_dd >= 0.05],
            ["bear", "correction"],
            default="near_peak",
        ),
        index=dates,
    )
    trials = {
        f"{i:03}": annual_sharpe(frame.net.pct_change().loc["2017":])
        for i, frame in frames.items()
    }
    manifest["trial_sharpes"] = trials
    manifest["command"] = "uv run quant walk-forward --output runs/m5-replay"
    manifest["versions"] = {"numpy": np.__version__, "pandas": pd.__version__}
    manifest["source_sha256"] = {
        p.relative_to(REPO_ROOT).as_posix(): sha256(p.read_bytes()).hexdigest()
        for p in sorted((REPO_ROOT / "src/quant").rglob("*.py"))
    }
    manifest["policy"] = (
        "rolling exposure, carried book, TRI Sharpe and at least 3/5 wins"
    )
    summary = {}
    rows = []
    paths = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        out = Path(tmp) / "run"
        out.mkdir()
        for i in CANDIDATES:
            frame = frames[i]
            np.testing.assert_allclose(
                frame.benchmark.pct_change().iloc[1:],
                tri.loc[frame.index].pct_change().iloc[1:],
                rtol=0,
                atol=1e-12,
            )
            replay(i, store, rights, frame)
            stats, annual, test, nav = evaluate(frame, list(trials.values()), regimes)
            key = f"{i:03}"
            summary[key] = stats
            rows.extend(dict(experiment=key, **row) for row in annual)
            paths[key] = nav.net
            test.to_csv(out / f"returns-{key}.csv", index_label="date")
            paths["TRI"] = nav.benchmark
        for s, p in zip(
            summary.values(), holm([s["p"] for s in summary.values()]), strict=True
        ):
            s["holm"] = p
        pd.DataFrame(rows).to_csv(out / "folds.csv", index=False)
        for name, data in [("manifest", manifest), ("summary", summary)]:
            (out / f"{name}.json").write_text(
                json.dumps(data, indent=2, allow_nan=False), encoding="utf8"
            )
        from quant.metrics.walkforward_report import render

        render(out, summary, rows, pd.DataFrame(paths))
        out.rename(output)
    print(output / "report.html")
