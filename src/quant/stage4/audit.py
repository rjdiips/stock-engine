"""Stage 4 input boundaries, development identity and settlement checks."""

import csv
import io
import json
import tomllib
from dataclasses import asdict, dataclass
from hashlib import file_digest, sha256

import numpy as np
import pandas as pd

from quant.config import REPO_ROOT
from quant.data.pit import PITStore
from quant.engine import CostModel, Settings
from quant.engine.costs import ZERO, money
from quant.engine.rights import load_rights
from quant.m51.engine import ratio_of
from quant.registration import DIGEST
from quant.walkforward import CONFIG, archive

from .trust import RELEASE_DIGEST


@dataclass(frozen=True)
class Window:
    first: int
    last: int
    anchor: str
    dry_run: bool

    @classmethod
    def registered(cls, record):
        w = record["window"]
        return cls(int(w["start"][:4]), int(w["end"][:4]), w["anchor"], False)


REHEARSAL = Window(2017, 2021, "2016-12-30", True)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def tri_prefix(path, dates, *, standalone=False):
    # The TRI cache may contain other years. Read exactly one record per session,
    # without a buffered read-ahead or the general report's later-year check.
    with path.open("rb", buffering=0) as stream:
        data = b"".join(stream.readline() for _ in range(len(dates) + 1))
        if standalone and stream.read(1):
            raise ValueError("Unexpected extra benchmark rows")
        return data


def read_levels(path, dates, *, standalone=False):
    data = tri_prefix(path, dates, standalone=standalone)
    frame = pd.read_csv(io.BytesIO(data), parse_dates=["Date"], index_col="Date")
    levels = frame.TotalReturnsIndex
    if (
        not levels.index.as_unit("ns").equals(dates.as_unit("ns"))
        or not np.isfinite(levels).all()
        or (levels <= 0).any()
    ):
        raise ValueError("Missing or misaligned TRI levels")
    return levels, sha256(data).hexdigest()


def check_prefix(new, old, cutoff):
    with (
        new.open(encoding="utf8", newline="") as f,
        old.open(encoding="utf8", newline="") as g,
    ):
        rows = csv.reader(f)
        header = next(rows)
        col = header.index("sold" if "sold" in header else "date")
        prefix = [header] + [row for row in rows if row[col][:10] <= cutoff]
        if prefix != list(csv.reader(g)):
            raise ValueError(f"Development replay changed: {old.name}")


DEVELOPMENT_SESSIONS = (
    "c2a4ac4cba045bf98bbf9b708f5095bc31c6d4bd90622b7d8b38a1d1c284cb42"
)


def session_digest(dates):
    return sha256("\n".join(dates.strftime("%Y-%m-%d")).encode()).hexdigest()


def check_calendar(dates, window, expected=None):
    if (
        dates.empty
        or session_digest(dates[dates.year <= 2021]) != DEVELOPMENT_SESSIONS
        or (not window.dry_run and session_digest(dates) != expected)
        or not dates.is_unique
        or not dates.is_monotonic_increasing
        or dates[0] != pd.Timestamp("2015-01-01")
        or dates[-1].year != window.last
        or dates[-1].month != 12
        or dates[-1].day < 28
        or set(dates.year) != set(range(2015, window.last + 1))
        or dates[dates.year < window.first][-1] != pd.Timestamp(window.anchor)
    ):
        raise ValueError("Incomplete or out-of-window session calendar")


def validate_panel(store, dates):
    bars = store.read("bars")
    fields = bars[["open", "high", "low", "close", "adj_close"]]
    if (
        bars.duplicated(["date", "symbol"]).any()
        or not bars.date.isin(dates).all()
        or not np.isfinite(fields.values).all()
        or (fields <= 0).any().any()
    ):
        raise ValueError("Invalid or ambiguous equity marks")
    ids = pd.read_parquet(
        store.root / "membership.parquet",
        columns=["symbol", "isin", "series", "date", "member"],
    )
    members = ids[ids.member]
    if (
        members.duplicated(["date", "symbol"]).any()
        or not members.date.isin(dates).all()
        or members["isin"].isna().any()
        or not members["isin"].str.startswith("INE").all()
        or not members.series.eq("EQ").all()
        or members.groupby("date").size().max() > 30
        or members["isin"].str[:7].groupby(members.symbol).nunique().gt(1).any()
    ):
        raise ValueError("Ambiguous member identity")
    keys = ["date", "symbol"]
    if (
        not pd.MultiIndex.from_frame(members[keys])
        .isin(pd.MultiIndex.from_frame(bars[keys]))
        .all()
    ):
        raise ValueError("Missing member marks")
    actions = store.read("corporate_actions")
    if (
        not actions.ex_date.isin(dates).all()
        or not actions.type.isin(["split", "dividend"]).all()
        or actions.duplicated(["symbol", "type", "ex_date"]).any()
        or not np.isfinite(actions.value).all()
        or (actions.value <= 0).any()
    ):
        raise ValueError("Unresolved corporate action")


# An external release requires separate authorization and an independently
# reviewed data vintage. No release is trusted by this registration.
def authorized_release(record, today):
    if RELEASE_DIGEST is None or today.isoformat() <= record["window"]["end"]:
        raise ValueError("Stage 4 is sealed. Only --dry-run is available.")
    raw = (CONFIG / "stage4-release.json").read_bytes()
    if sha256(raw).hexdigest() != RELEASE_DIGEST:
        raise ValueError("Unapproved Stage 4 release")
    release = json.loads(raw)
    if (
        release["registration"] != DIGEST
        or release["window"] != record["window"]
        or not release["authorization"]
        or not release["data_vintage"]
        or not record["window"]["end"] < release["authorized_on"] <= today.isoformat()
        or release["calendar_and_events_reviewed"] is not True
    ):
        raise ValueError("Incomplete authorization or vintage review")
    from .release import Case, validate_scope

    validate_scope(release, record, False)
    case = Case(release["data_vintage"], False)
    if case.check() != release or digest(case.root / "release.json") != RELEASE_DIGEST:
        raise ValueError("Release does not match the reviewed vintage")
    return release


def preflight(record, window, release=None):
    if window == REHEARSAL:
        root = REPO_ROOT / "data/pit_2015_2021"
    elif window == Window.registered(record) and RELEASE_DIGEST and release:
        root = REPO_ROOT / "data/pit_stage4"
    else:
        raise ValueError("Registered holdout is sealed")
    if release is not None:
        from .release import validate_scope

        validate_scope(release, record, window.dry_run)
        if digest(root / "pit.json") != release["pit_sha256"]:
            raise ValueError("Snapshot vintage mismatch")
    prepared = _inspect_inputs(record, window, root, release)
    from .vintage import notice_audit

    store, _, tri, _, metadata = prepared
    notices = notice_audit(store, tri.index)
    metadata["notices_reviewed"] = len(notices["review"])
    return prepared


def _inspect_inputs(record, window, root, release=None):
    pit = json.loads((root / "pit.json").read_text())
    if (
        pit["end"] != f"{window.last}-12-31"
        or pit["start"] != "2015-01-01"
        or (pit["size"], pit["lookback"], pit["buffer"]) != (30, 60, 5)
    ):
        raise ValueError("Unexpected snapshot dates")
    roles = {role: int(name.split("-")[1]) for role, name in record["roles"].items()}
    manifests = {
        i: json.loads((archive(i) / "run.json").read_text()) for i in roles.values()
    }
    if window.dry_run and any(m["universe"] != pit for m in manifests.values()):
        raise ValueError("Snapshot differs from registered development inputs")
    # Never hash or parse the mixed-year calendar audit or the full TRI file.
    for name in (
        "membership.parquet",
        "exceptions.csv",
        "calendar",
        "corporate_actions",
        "bars",
    ):
        path = root / name if "." in name else root / "processed" / f"{name}.parquet"
        if digest(path) != pit["checksums"][name]:
            raise ValueError(f"Snapshot drift: {name}")
    store = PITStore(root)
    dates = pd.DatetimeIndex(store.read("calendar").date)
    expected = None
    if not window.dry_run:
        from .release import admission

        _, access = admission(False)
        expected = access["sessions_sha256"]
    check_calendar(dates, window, expected)
    tri, tri_hash = read_levels(
        store.raw_dir / "nifty50_tri.csv", dates, standalone=not window.dry_run
    )
    validate_panel(store, dates)
    exception_file = root / "exceptions.csv"
    raw = exception_file.read_bytes()
    if sha256(raw).hexdigest() != pit["checksums"]["exceptions.csv"]:
        raise ValueError("Exception inventory changed")
    store.exceptions = pd.read_csv(io.BytesIO(raw), parse_dates=["date"])
    if not store.exceptions.date.isin(dates).all():
        raise ValueError("Off-calendar exception")
    # The frozen rights loader expects a filesystem path. Give it a private
    # copy of the same verified bytes used by held-event checks.
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace

    with TemporaryDirectory() as tmp:
        (Path(tmp) / "exceptions.csv").write_bytes(raw)
        rights = load_rights(
            SimpleNamespace(root=Path(tmp), read=store.read),
            REPO_ROOT / "data/raw/equities",
        )
    cutoff = pd.Timestamp(record["window"]["anchor"])
    if release is not None and (
        tri_hash != release["tri_sha256"]
        or rights.archives != release["rights_archives"]
        or digest(store.table_path("calendar")) != release["calendar_sha256"]
    ):
        raise ValueError("Unapproved calendar, rights or benchmark")
    # Compare the original development portion of the schedule to the lock.
    original_rights = asdict(rights)
    original_rights["offers"] = [
        o for o in original_rights["offers"] if o["ex_date"] <= cutoff
    ]
    original_rights["archives"] = {
        k: v for k, v in rights.archives.items() if k[:8] <= cutoff.strftime("%Y%m%d")
    }
    inputs = {}
    for role, i in roles.items():
        config = tomllib.loads((CONFIG / f"exp-{i:03}.toml").read_text())
        settings = Settings(**config["settings"])
        costs = CostModel.load(CONFIG / config["costs"])
        expected = {
            "strategy": config["strategy"],
            "start": config["start"],
            "end": config["end"],
            "settings": asdict(settings) | {"blocked": []},
            "cost_periods": costs.periods,
            "rights": {"policy": record["rights"], **original_rights},
        }
        if json.loads(json.dumps(expected, default=str)) != {
            k: manifests[i][k] for k in expected
        }:
            raise ValueError("Execution terms changed")
        nav = pd.read_csv(
            archive(i) / "nav.csv",
            parse_dates=["date"],
            index_col="date",
            float_precision="round_trip",
        )
        if not nav.index.as_unit("ns").equals(
            dates[dates <= cutoff][settings.warmup :].as_unit("ns")
        ):
            raise ValueError("Inconsistent scored sessions")
        ref = tri.loc[nav.index]
        if not np.allclose(
            ref / ref.iloc[0], nav.benchmark / nav.benchmark.iloc[0], rtol=0, atol=1e-12
        ):
            raise ValueError("Archived TRI mismatch")
        inputs[role] = (i, config, settings, costs, nav)
    metadata = {
        "snapshot": pit,
        "tri_prefix_sha256": tri_hash,
        "rights_archives": rights.archives,
    }
    return store, rights, tri, inputs, metadata


def reconcile(result, settings, prices, exceptions):
    cash = money(settings.capital)
    pending = ZERO
    positions = {}
    entries = iter(result.ledger)
    entry = next(entries, None)
    claims = {}
    for row in result.rights:
        claims[row.date] = claims.get(row.date, ZERO) + row.value
    splits = {}
    for row in result.splits:
        splits.setdefault(row.date, []).append(row)
    for d in result.daily:
        cash += pending
        pending = ZERO
        for sym in exceptions.get(d.date, ()):
            if positions.get(sym):
                raise ValueError(f"Unresolved held event: {sym} {d.date}")
        for split in splits.get(d.date, ()):
            if positions.get(split.symbol, 0) != split.before:
                raise ValueError("Split quantity mismatch")
            if split.after != int(split.before * ratio_of(split.ratio)):
                raise ValueError("Incorrect split award")
            if split.after:
                positions[split.symbol] = split.after
        while entry is not None and entry.date == d.date:
            gross = money(entry.qty * entry.price)
            signed = -gross if entry.side == "buy" else gross
            if (
                entry.qty <= 0
                or entry.price <= 0
                or gross != entry.gross
                or entry.net_cash_flow != signed - entry.fees.total
            ):
                raise ValueError("Invalid ledger cash flow")
            if entry.side in ("buy", "sell"):
                qty = positions.get(entry.symbol, 0) + (
                    entry.qty if entry.side == "buy" else -entry.qty
                )
                if qty < 0:
                    raise ValueError("Uncovered sale")
                if qty:
                    positions[entry.symbol] = qty
                else:
                    positions.pop(entry.symbol, None)
            elif entry.side == "dividend":
                if positions.get(entry.symbol) != entry.qty:
                    raise ValueError("Dividend quantity mismatch")
            elif entry.side != "rights_sale":
                raise ValueError("Unknown ledger entry")
            if entry.side in ("sell", "rights_sale") and entry.net_cash_flow > 0:
                pending += entry.net_cash_flow
            else:
                cash += entry.net_cash_flow
            entry = next(entries, None)
        stocks = sum((prices[d.date][s] * q for s, q in positions.items()), ZERO)
        if (
            positions != d.positions
            or cash != d.cash
            or pending != d.unsettled
            or d.rights_value != claims.get(d.date, ZERO)
            or cash + pending + stocks + d.rights_value != d.nav
        ):
            raise ValueError(f"Unreconciled book at {d.date}")
    if entry is not None:
        raise ValueError("Unconsumed ledger rows")
