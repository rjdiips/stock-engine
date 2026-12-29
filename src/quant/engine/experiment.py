"""TOML-driven fixed basket for exercising the execution engine."""

import csv
import json
import tomllib
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from quant.config import DEFAULT_EVENTS_FILE, REPO_ROOT
from quant.data.quality import load_reviewed_events, run_quality_checks
from quant.data.store import ParquetStore
from quant.registration import guard_family

from .backtest import run_backtest
from .broker import Order, Rejection, Settings
from .costs import Charges, CostModel
from .portfolio import Daily, Disposal, Entry, Split
from .rights import Claim, load_rights


class Basket:
    def __init__(self, weights):
        self.weights = weights

    def on_bar(self, ctx):
        return self.weights if ctx.is_rebalance_bar() else None


def write_csv(path, kind, rows):
    columns = [f.name for f in fields(kind) if f.name != "fees" or kind != Entry]
    if kind == Entry:
        columns.extend(f.name for f in fields(Charges))
    with path.open("x", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            record = asdict(row)
            if kind == Entry:
                record.update(record.pop("fees"))
            if kind == Daily:
                record["positions"] = json.dumps(record["positions"], sort_keys=True)
            writer.writerow(record)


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
    snapshot = None
    if name:
        from quant.data.pit import PITStore
        from quant.strategies import Signal

        guard_family(name, end)

        if (
            weights
            or not universe
            or Path(universe).name != universe
            or universe in (".", "..")
        ):
            raise ValueError(
                "Named strategies require a PIT snapshot and no static weights"
            )
        store = PITStore(root / universe)
        snapshot = store.verify()
        if (snapshot["size"], snapshot["lookback"], snapshot["buffer"]) != (30, 60, 5):
            raise ValueError("M4 requires the registered 30/60/5 liquidity universe")
        if str(start) != snapshot["start"] or str(end) != snapshot["end"]:
            raise ValueError(
                "Experiment dates must match the PIT window, including warm-up"
            )
        strategy = Signal(name)
        status = "warn" if snapshot["unmodelled"] else "pass"
        print(
            f"PIT snapshot verified. {snapshot['unmodelled']} events in exceptions.csv."
        )
    else:
        if universe:
            raise ValueError("Static baskets cannot use PIT configuration")
        store = ParquetStore(root)
        quality = run_quality_checks(
            store, reviewed_events=load_reviewed_events(DEFAULT_EVENTS_FILE)
        )
        status = quality.status
        if status == "fail":
            raise ValueError(
                "Data validation failed. Run quant data check for details."
            )
        for check in quality.checks:
            if check.status == "warn":
                print(f"Warning: {check.summary}")
        strategy = Basket(weights)
    if rights and snapshot is None:
        raise ValueError("Rights replay requires a verified PIT snapshot")
    plan = load_rights(store, root / "raw" / "equities") if rights else None
    result = run_backtest(
        store, strategy, settings, start=start, end=end, costs=costs, rights=plan
    )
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
            "survivorship_bias": snapshot is None,
            "strategy": name,
            "universe": snapshot,
            "weights": weights,
            "settings": asdict(settings),
            "cost_periods": costs.periods,
            "start": start,
            "end": end,
            "quality": status,
            "report": report,
        }
        if plan is not None:
            write_csv(out / "rights.csv", Claim, result.rights)
            metadata["rights"] = {
                "policy": "listed_next_open_or_lapse_v1",
                **asdict(plan),
            }
        metadata["settings"]["blocked"] = sorted(settings.blocked)
        (out / "run.json").write_text(
            json.dumps(metadata, default=str, indent=2), encoding="utf8"
        )
        from quant.metrics.analysis import publish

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
            rights=plan,
        )
        out.rename(destination)
    out = destination
    print(f"Report: {out / 'report.html'}")
    if snapshot is None:
        print("Static basket, survivorship bias applies. NAV is pre-tax.")
    print(
        f"{len(result.daily)} sessions, {len(result.rejected)} rejected quantities, final NAV INR {result.daily[-1].nav}"
    )
    print(f"Output: {out}")
