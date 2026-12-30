"""Offline source reconciliation. Never enumerate the shared market caches."""

import io
from hashlib import sha256

import pandas as pd

from quant.config import REPO_ROOT
from quant.data.adjustments import future_split_factor
from quant.data.archive import parse_archive
from quant.data.pit import normalise_bars
from quant.data.schema import coerce_table
from quant.data.universe import membership
from quant.m51.actions import checked_actions

from .audit import REHEARSAL, Window, _inspect_inputs, digest, tri_prefix


def compare(name, expected, actual):
    try:
        pd.testing.assert_frame_equal(
            expected.reset_index(drop=True),
            actual.reset_index(drop=True),
            check_exact=True,
            check_dtype=False,
        )
    except AssertionError as exc:
        raise ValueError(f"Source reconstruction differs for {name}") from exc


def rebuild(store, dates, read):
    def daily(day):
        frame = parse_archive(read(f"{day:%Y%m%d}.zip"), day)
        if (
            not frame.date.eq(day).all()
            or not (frame.series.eq("EQ") & frame.volume.gt(0)).any()
        ):
            raise ValueError(f"Unconfirmed session {day}")
        return frame

    market = pd.concat([daily(day) for day in dates], ignore_index=True)
    roster = membership(market, dates, lookback=60, size=30, buffer=5)
    compare("roster", roster, pd.read_parquet(store.root / "membership.parquet"))
    bars = market.loc[
        market.symbol.isin(roster[roster.member].symbol)
        & market.series.isin(["EQ", "BE", "BZ"])
    ].copy()
    if (
        bars.duplicated(["date", "symbol"]).any()
        or bars["isin"].str[:7].groupby(bars.symbol).nunique().gt(1).any()
    ):
        raise ValueError("Ambiguous issuer history")
    records = pd.concat(
        [
            pd.read_json(io.BytesIO(read(f"actions-{y}.json")))
            for y in dates.year.unique()
        ]
    )
    actions, other, audit = checked_actions(bars, records)
    scaled, events = normalise_bars(bars, actions)
    for name, frame in [("bars", scaled), ("corporate_actions", events)]:
        compare(name, coerce_table(name, frame), store.read(name))
    if other.to_csv(index=False, lineterminator="\n") != (
        store.root / "exceptions.csv"
    ).read_text(encoding="utf8"):
        raise ValueError("Source reconstruction differs for exceptions")
    return audit


def notice_audit(store, dates):
    roster = pd.read_parquet(
        store.root / "membership.parquet", columns=["date", "symbol", "isin", "series"]
    )
    panel = roster[
        roster.symbol.isin(store.read("bars").symbol)
        & roster.series.isin(["EQ", "BE", "BZ"])
    ]
    records = pd.concat(
        [
            pd.read_json(REPO_ROOT / "data/raw/equities" / f"actions-{y}.json")
            for y in dates.year.unique()
        ]
    )
    actions, other, notices = checked_actions(panel, records)
    # Only the dividend units change in the stored event table.

    events = actions.copy()
    div = events.type == "dividend"
    events.loc[div, "value"] /= future_split_factor(
        events.loc[div].rename(columns={"ex_date": "date"}), events
    )
    compare(
        "corporate_actions",
        coerce_table("corporate_actions", events),
        store.read("corporate_actions"),
    )
    compare("exceptions", other, store.exceptions)
    return notices


def inspect_vintage(record, dry_run, *, archive=None):
    if dry_run is not True:
        from .release import admission

        record, _ = admission(dry_run)
    window = REHEARSAL if dry_run else Window.registered(record)
    root = REPO_ROOT / "data" / ("pit_2015_2021" if dry_run else "pit_stage4")
    store, rights, tri, _, metadata = _inspect_inputs(record, window, root)
    dates = tri.index
    sources = {}

    def read(name):
        raw = (REPO_ROOT / "data/raw/equities" / name).read_bytes()
        sources[name] = sha256(raw).hexdigest()
        if archive is not None:
            archive.writestr("equities/" + name, raw)
        return raw

    if archive is not None:
        notices = rebuild(store, dates, read)
    else:
        for day in dates:
            read(f"{day:%Y%m%d}.zip")
        for year in dates.year.unique():
            read(f"actions-{year}.json")
        notices = notice_audit(store, dates)
    if any(sources.get(k) != v for k, v in rights.archives.items()):
        raise ValueError("Rights evidence changed")
    exceptions = store.exceptions.copy()
    exceptions["date"] = exceptions.date.dt.strftime("%Y-%m-%d")
    offers = {
        (o.parent, str(o.ex_date.date())): (
            "listed entitlement" if o.symbol else "lapse"
        )
        for o in rights.offers
        if o.denominator > 0
    }
    events = [
        dict(row, handling=offers.get((row["symbol"], row["date"]), "stop if held"))
        for row in exceptions.to_dict("records")
    ]
    pit = metadata["snapshot"]
    roster = pd.read_parquet(
        root / "membership.parquet", columns=["eligible", "member", "symbol"]
    )
    counts = {
        "sessions": len(dates),
        "actions": len(store.read("corporate_actions")),
        "unmodelled": len(events),
        "members": int(roster.loc[roster.member, "symbol"].nunique()),
        "candidates": int(roster.loc[roster.eligible, "symbol"].nunique()),
    }
    if any(pit[k] != v for k, v in counts.items()):
        raise ValueError("Inconsistent snapshot counts")
    evidence = {
        "pit_sha256": digest(root / "pit.json"),
        "calendar_sha256": digest(store.table_path("calendar")),
        "tri_sha256": metadata["tri_prefix_sha256"],
        "rights_archives": rights.archives,
        "counts": counts | {"marks": len(store.read("bars"))},
        "sessions_by_year": {
            str(y): int((dates.year == y).sum()) for y in dates.year.unique()
        },
        "exceptions": events,
    }
    inventory = {
        "sources": sources,
        "notices": notices,
        "snapshot": {
            key: pit["checksums"][key]
            for key in (
                "bars",
                "membership.parquet",
                "calendar",
                "corporate_actions",
                "exceptions.csv",
            )
        },
    }
    if archive is not None:
        for name, expected in inventory["snapshot"].items():
            path = root / name if "." in name else store.table_path(name)
            save(
                archive, path.relative_to(root).as_posix(), path.read_bytes(), expected
            )
        save(
            archive,
            "pit.json",
            (root / "pit.json").read_bytes(),
            evidence["pit_sha256"],
        )
        save(
            archive,
            "raw/nifty50_tri.csv",
            tri_prefix(store.raw_dir / "nifty50_tri.csv", dates),
            evidence["tri_sha256"],
        )
    return evidence, inventory


def save(archive, name, data, expected):
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"Input changed during archival: {name}")
    archive.writestr(name, data)
