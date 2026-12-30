"""Offline development-only validation of the registered M5 experiment set."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from quant.config import REPO_ROOT
from quant.metrics.analysis import ScaledFees
from quant.metrics.robustness import summarize
from quant.metrics.significance import holm
from quant.registration import verify
from quant.robustness import execution_settings, regimes, scenarios
from quant.stage4.audit import REHEARSAL, preflight
from quant.strategies import Signal
from quant.walkforward import (
    CANDIDATES,
    FAMILY,
    YEARS,
    annual_sharpe,
    archive,
    evaluate,
    frozen_inputs,
    validate_protocol,
)

from .engine import NativePortal, run_backtest


def check_bytes(path, expected):
    raw = path.read_bytes()
    candidates = [raw]
    if path.suffix == ".toml":
        lf = raw.replace(b"\r\n", b"\n")
        candidates.extend([lf, lf.replace(b"\n", b"\r\n")])
    if not any(sha256(b).hexdigest() == expected for b in candidates):
        raise ValueError(f"Frozen input changed: {path.name}")


def held_events(result, events):
    holdings = {}
    exceptions = {}
    for row in events.itertuples():
        exceptions.setdefault(row.date, []).append(row)
    policies = {}
    for c in result.rights:
        policies.setdefault((c.date, c.parent), []).append(c.status)
    for day in result.daily:
        for e in exceptions.get(day.date, ()):
            if qty := holdings.get(e.symbol):
                statuses = policies.get((day.date, e.symbol))
                if "rights" not in e.subject.lower() or not statuses:
                    raise ValueError(f"Unmodelled held event {e.symbol} {day.date}")
                yield {
                    "date": day.date,
                    "symbol": e.symbol,
                    "quantity": qty,
                    "policy": ",".join(statuses),
                }
        holdings = day.positions


def check_path(book, frame, column):
    if len(book.daily) != len(frame) or any(
        d.date != row.Index
        or float(d.nav) != getattr(row, column)
        or (column == "net" and float(d.exposure) != row.exposure)
        for d, row in zip(book.daily, frame.itertuples(), strict=True)
    ):
        raise ValueError(f"Development path changed: {column}")


def grid(out, portal, rights, events, frames, locked, labels):
    cases = [c for i in (11, 12) for c in scenarios(i)]
    audit = []
    out.mkdir()
    for case in cases:
        cfg, settings, costs = locked[case.experiment]
        book = run_backtest(
            portal,
            case.signal,
            execution_settings(settings, case),
            start=cfg["start"],
            end=cfg["end"],
            rights=rights,
            costs=ScaledFees(costs, case.fees),
        )
        name = f"{case.experiment:03}-{case.name}"
        for e in held_events(book, events):
            audit.append({"experiment": case.experiment, "scenario": case.name, **e})
        ref = {"baseline": "net", "0x": "gross", "2x": "stress"}.get(case.name)
        if ref:
            check_path(book, frames[case.experiment], ref)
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
                for d in book.daily
            ]
        ).set_index("date")
        for label, dates in [
            ("fills", [e.date for e in book.ledger if e.side != "dividend"]),
            ("rejections", [e.date for e in book.rejected]),
        ]:
            daily[label] = (
                pd.Series(dates).value_counts().reindex(daily.index, fill_value=0)
            )
        daily.to_csv(out / f"{name}.csv")
    pd.DataFrame(audit).to_csv(out / "events.csv", index=False)
    summarize(out, frames, labels, cases)
    old = REPO_ROOT / "runs/m5-robustness-verified"
    for name in ("summary.csv", "regimes.csv", "folds.csv", "events.csv"):
        pd.testing.assert_frame_equal(
            pd.read_csv(old / name), pd.read_csv(out / name), check_exact=True
        )
    if json.loads((old / "evidence.json").read_bytes()) != json.loads(
        (out / "evidence.json").read_bytes()
    ):
        raise ValueError("Scenario path hashes or deflated Sharpe changed")
    print(f"{len(cases)} robustness scenarios matched", flush=True)


def validate(output, *, robustness=True):
    if output.exists():
        raise FileExistsError(output)
    record = verify(development=True)
    manifest = validate_protocol()
    for name, h in manifest["inputs"].items():
        check_bytes(REPO_ROOT / name, h)
    store, rights, tri, _, meta = preflight(record, REHEARSAL)

    # frozen_inputs only needs the previously verified snapshot, never the
    # full-cache PITStore.verify() implementation.
    class Snapshot:
        def verify(self):
            return meta["snapshot"]

    locked = {i: frozen_inputs(i, Snapshot(), rights) for i in CANDIDATES}
    frames = {
        i: pd.read_csv(
            archive(i) / "nav.csv",
            index_col="date",
            parse_dates=True,
            float_precision="round_trip",
        )
        for i in FAMILY
    }
    for frame in frames.values():
        if not frame.index.as_unit("ns").equals(tri.index[252:].as_unit("ns")):
            raise ValueError("Trial calendar changed")
        np.testing.assert_allclose(
            frame.benchmark.pct_change().iloc[1:],
            tri.loc[frame.index].pct_change().iloc[1:],
            rtol=0,
            atol=1e-12,
        )
    labels = regimes(tri)
    trials = [annual_sharpe(f.net.pct_change().loc["2017":]) for f in frames.values()]
    portal = NativePortal(store, tri.index[-1])
    old = json.loads((REPO_ROOT / "runs/m5-development/summary.json").read_bytes())
    summary = {}
    rows = []
    paths = {}
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        out = Path(tmp) / "verified"
        out.mkdir()
        for i in CANDIDATES:
            frame = frames[i]
            cfg, settings, costs = locked[i]
            for year in YEARS:
                prior = frame.loc[: str(year)]
                book = run_backtest(
                    portal,
                    Signal(cfg["strategy"]),
                    settings,
                    rights=rights,
                    costs=costs,
                    start=cfg["start"],
                    end=prior.index[-1],
                )
                list(held_events(book, store.exceptions))
                check_path(book, prior, "net")
            stats, annual, test, nav = evaluate(frame, trials, labels)
            paths[f"{i:03}"] = nav.net
            paths["TRI"] = nav.benchmark
            key = f"{i:03}"
            summary[key] = stats
            rows.extend(dict(experiment=key, **row) for row in annual)
            test.to_csv(out / f"returns-{key}.csv", index_label="date")
            print(key, "five cutoffs matched", flush=True)
        for key, p in zip(
            summary, holm([s["p"] for s in summary.values()]), strict=True
        ):
            summary[key]["holm"] = p
        if json.loads(json.dumps(summary, allow_nan=False)) != old:
            raise ValueError("Development statistics changed")
        (out / "summary.json").write_text(
            json.dumps(summary, indent=2, allow_nan=False)
        )
        pd.DataFrame(rows).to_csv(out / "folds.csv", index=False)
        from quant.metrics.walkforward_report import render

        manifest.update(
            {
                "registration": record["id"],
                "inputs_verified": meta,
                "robustness": robustness,
                "trial_sharpes": dict(
                    zip((f"{i:03}" for i in FAMILY), trials, strict=True)
                ),
                "source_sha256": {
                    p.relative_to(REPO_ROOT).as_posix(): sha256(
                        p.read_bytes()
                    ).hexdigest()
                    for p in sorted((REPO_ROOT / "src/quant").rglob("*.py"))
                },
            }
        )
        (out / "manifest.json").write_text(
            json.dumps(manifest, indent=2, allow_nan=False)
        )

        for name in ("folds.csv", "returns-011.csv", "returns-012.csv"):
            pd.testing.assert_frame_equal(
                pd.read_csv(out / name),
                pd.read_csv(REPO_ROOT / "runs/m5-development" / name),
                check_exact=True,
            )
        render(out, summary, rows, pd.DataFrame(paths))
        if robustness:
            grid(
                out / "robustness",
                portal,
                rights,
                store.exceptions,
                frames,
                locked,
                labels,
            )
        verify(development=True)
        out.rename(output)
    print(output)
