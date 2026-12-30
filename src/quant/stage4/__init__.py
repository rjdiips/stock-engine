"""Joint Stage 4 evaluation. Only a development rehearsal is enabled in v1."""

import json
import shutil
import sys
from contextlib import suppress
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
import pandas as pd

from quant.config import REPO_ROOT
from quant.engine.broker import Order, Rejection
from quant.engine.experiment import write_csv
from quant.engine.portfolio import Daily, Disposal, Entry, Split
from quant.engine.rights import Claim
from quant.m51.checks import verify_claims, verify_disposals
from quant.m51.engine import NativePortal, run_backtest
from quant.metrics.analysis import ScaledFees
from quant.registration import DIGEST, RECORD, verify
from quant.strategies import Signal
from quant.walkforward import archive

from .audit import (
    REHEARSAL,
    Window,
    authorized_release,
    check_prefix,
    digest,
    preflight,
    reconcile,
)
from .ledger import custody
from .ledger import now as now
from .ledger import write_once as write_once
from .score import score, verdict


def verify_payload(stage, record):
    """Require both roles and every diagnostic before making results visible."""
    expected = {"summary.json", "report.html"}
    roles = record["roles"]
    for role in roles:
        expected.update(f"{role}/{name}.csv" for name in ("paths", "returns"))
        for scenario in ("gross", "net", "stress"):
            expected.update(
                f"{role}/{scenario}/{name}.csv"
                for name in (
                    "daily",
                    "fifo",
                    "ledger",
                    "orders",
                    "orders_rejected",
                    "rights",
                    "splits",
                )
            )
    actual = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
    if actual != expected or any(
        (stage / n).stat().st_size == 0 or (stage / n).resolve() != stage.resolve() / n
        for n in expected
    ):
        raise ValueError("Incomplete joint publication")
    summary = json.loads((stage / "summary.json").read_bytes())
    if (
        summary["mode"] != record["mode"]
        or {r: v["experiment"] for r, v in summary["roles"].items()} != roles
    ):
        raise ValueError("Report scope differs from reservation")


def reserve_and_publish(root, record, evaluate, *, ledger=None):
    """The first durable exclusive record is the irreversible boundary."""
    if (
        record.get("real_look_consumed") or record.get("mode") == "stage4"
    ) and ledger is None:
        raise ValueError("External reservation required")
    reservation = record | {"reserved_utc": now()}
    authority = root if ledger is None else ledger
    if ledger is not None and (
        ledger == root
        or any((ledger / name).exists() for name in ("invalid.json", "published.json"))
    ):
        raise FileExistsError("Invalid or already used custody directory")
    write_once(authority / "reserved.json", reservation)
    stage = root / ".private"
    try:
        if ledger is not None:
            write_once(root / "reserved.json", reservation)
        stage.mkdir(mode=0o700)
        evaluate(stage)
        if "roles" in record:
            verify_payload(stage, record)
        checksums = {
            p.relative_to(stage).as_posix(): digest(p)
            for p in sorted(stage.rglob("*"))
            if p.is_file()
        }
        write_once(
            stage / "completed.json",
            {"id": record["id"], "completed_utc": now(), "files": checksums},
        )
        if (root / "results").exists() or (authority / "invalid.json").exists():
            raise FileExistsError("Cannot publish or replace results")
        stage.rename(root / "results")
    except BaseException as exc:
        failure = {"id": record["id"], "failed_utc": now(), "error": type(exc).__name__}
        for path in {root, authority}:
            with suppress(OSError):
                write_once(path / "invalid.json", failure)
        raise
    # If this final receipt fails, the reservation remains consumed. Never
    # classify an already published report as an unpublished simulation.
    if ledger is not None:
        write_once(
            ledger / "published.json",
            {
                "id": record["id"],
                "published_utc": now(),
                "manifest_sha256": digest(root / "results/completed.json"),
            },
        )


def save_book(book, out, i, scenario, reference):
    out.mkdir()
    for name, kind, rows in [
        ("daily", Daily, book.daily),
        ("orders", Order, book.orders),
        ("orders_rejected", Rejection, book.rejected),
        ("ledger", Entry, book.ledger),
        ("fifo", Disposal, book.closed),
        ("splits", Split, book.splits),
        ("rights", Claim, book.rights),
    ]:
        file = out / f"{name}.csv"
        write_csv(file, kind, rows)
        if scenario == "net" or name == "rights":
            old = file.name if scenario == "net" else f"rights_{scenario}.csv"
            check_prefix(file, archive(i) / old, "2021-12-31")
    prefix = [d for d in book.daily if d.date <= reference.index[-1]]
    if len(prefix) != len(reference) or any(
        d.date != day or float(d.nav) != value
        for d, (day, value) in zip(prefix, reference[scenario].items(), strict=True)
    ):
        raise ValueError("Archived development NAV mismatch")


def check_rehearsal(stats, i):
    """The five-year surrogate must reproduce the sealed development evidence."""
    old = json.loads((REPO_ROOT / "runs/m5-development/summary.json").read_text())[
        f"{i:03}"
    ]
    for name in ("gross", "net", "stress", "mix", "tri"):
        original = old["benchmark" if name == "tri" else name]
        for key in ("total_return", "cagr", "sharpe", "max_drawdown", "volatility"):
            if not np.isclose(stats[name][key], original[key], rtol=0, atol=1e-10):
                raise ValueError("Development metric mismatch")
    for key in ("p", "gap_ci", "cagr_ci", "sharpe_ci"):
        if not np.allclose(stats["bootstrap"][key], old[key], rtol=0, atol=1e-10):
            raise ValueError("Development bootstrap mismatch")


def replay_books(stage, prepared, record, *, prefix):
    store, rights, tri, roles, _ = prepared
    if prefix:
        tri = tri.loc[: record["window"]["anchor"]]
        if tri.empty or str(tri.index[-1].date()) != record["window"]["anchor"]:
            raise ValueError("Missing development anchor")
    portal = NativePortal(store, tri.index[-1])
    prices = {d: data[1] for d, data in portal._execution().items()}
    exceptions = {}
    for e in store.exceptions.itertuples():
        if "rights" not in e.subject.lower():
            exceptions.setdefault(e.date, []).append(e.symbol)
    for role, (i, cfg, settings, costs, reference) in roles.items():
        output = stage / role
        output.mkdir()
        books = {}
        for name, factor in zip(
            ("gross", "net", "stress"), record["cost_multipliers"], strict=True
        ):
            options = replace(
                settings,
                spread_bps=settings.spread_bps * factor,
                impact_bps=settings.impact_bps * factor,
            )
            book = run_backtest(
                portal,
                Signal(cfg["strategy"]),
                options,
                rights=rights,
                costs=ScaledFees(costs, factor),
                start=cfg["start"],
                end=tri.index[-1],
            )
            save_book(book, output / name, i, name, reference)
            if (
                not pd.DatetimeIndex([d.date for d in book.daily])
                .as_unit("ns")
                .equals(tri.index[settings.warmup :].as_unit("ns"))
            ):
                raise ValueError("Incomplete session coverage")
            reconcile(book, options, prices, exceptions)
            verify_disposals(book, ScaledFees(costs, factor))
            verify_claims(book, rights, prices, options, ScaledFees(costs, factor))
            books[name] = book
        yield role, i, books, prices, tri, output


def verify_prefix(prepared, record):
    """Run the original development span only, before the reservation boundary."""
    with TemporaryDirectory() as tmp:
        for _ in replay_books(Path(tmp), prepared, record, prefix=True):
            pass


def evaluate_pair(stage, prepared, window, record):
    summary = {}
    for role, i, books, prices, tri, output in replay_books(
        stage, prepared, record, prefix=False
    ):
        summary[role] = score(books, tri, window, prices, output)
        summary[role]["experiment"] = record["roles"][role]
        if window.dry_run:
            check_rehearsal(summary[role], i)
    primary = summary["primary"]
    comparison = summary["comparison_only"]
    outcome = verdict(primary)
    if outcome == "invalid":
        raise ValueError("Required primary metric unavailable")
    report = {
        "mode": "development_rehearsal" if window.dry_run else "stage4",
        "window": asdict(window),
        "roles": summary,
        "illustrative_rule_result" if window.dry_run else "family_verdict": outcome,
        "primary_minus_comparison": {
            k: primary["net"][k] - comparison["net"][k]
            for k in ("total_return", "cagr", "sharpe", "max_drawdown", "volatility")
        },
    }
    verify(development=True)
    write_once(stage / "summary.json", report)
    from .report import render

    render(stage, report)


def archive_inputs(root, record):
    files = set(record["frozen_text_sha256"])
    files.add(RECORD.relative_to(REPO_ROOT).as_posix())
    files.update(
        p.relative_to(REPO_ROOT).as_posix()
        for p in (REPO_ROOT / "src/quant").rglob("*.py")
    )
    hashes = {}
    for name in sorted(files):
        dest = root / "inputs" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / name, dest)
        hashes[name] = digest(dest)
    return hashes


def run(*, dry_run=False, release_id=None):
    record = verify(development=True)
    if (
        record["authorized"]
        or record["status"] != "sealed"
        or record["looks_used"] != 0
    ):
        raise ValueError("Unexpected registration state")
    run_id = uuid4().hex
    ledger = None
    if dry_run is True:
        window, release = REHEARSAL, None
        if release_id is not None:
            from .release import Case

            release = Case(release_id, True).check()
        root = REPO_ROOT / "runs" / "stage4-dry" / run_id
    else:
        if release_id is not None:
            raise ValueError("Registered release selection is fixed")
        release = authorized_release(record, datetime.now(UTC).date())
        ledger = custody(release["access"])
        window = Window.registered(record)
        # One canonical family location, independent of user-supplied paths or run ID.
        root = REPO_ROOT / "runs" / "stage4" / record["id"]
        if root.exists():
            raise FileExistsError(
                "Family evaluation already reserved or pending review"
            )
    prepared = preflight(record, window, release)
    verify_prefix(prepared, record)
    if ledger is not None:
        custody(release["access"])
    if root.resolve() != root:
        raise ValueError("Redirected execution directory")
    root.mkdir(parents=True, exist_ok=False, mode=0o700)
    metadata = {
        "id": run_id,
        "registration": DIGEST,
        "mode": "development_rehearsal" if window.dry_run else "stage4",
        "authorization": "dry run only" if window.dry_run else release,
        "vintage_release": release,
        "development_prefix_verified": True,
        "real_look_consumed": not window.dry_run,
        "destination": str(root / "results"),
        "window": asdict(window),
        "roles": record["roles"],
        "inputs": prepared[-1],
        "code_and_config": archive_inputs(root, record),
        "versions": {
            "python": sys.version,
            "numpy": np.__version__,
            "pandas": pd.__version__,
        },
    }
    reserve_and_publish(
        root,
        metadata,
        lambda stage: evaluate_pair(stage, prepared, window, record),
        ledger=ledger,
    )
    return root / "results"
