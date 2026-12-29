"""Liquidity ranks at session close. No reference to a current constituent list."""

import numpy as np
import pandas as pd

from .archive import parse_archive


def reconcile(local, tri, load):
    """Add TRI-only dates only when the exchange also published trading activity."""
    local = pd.DatetimeIndex(local)
    tri = pd.DatetimeIndex(tri)
    if local.has_duplicates or tri.has_duplicates or not local.isin(tri).all():
        raise ValueError("Duplicate dates or incomplete TRI calendar")
    audit = pd.DataFrame({"date": tri.sort_values()})
    audit["added"] = ~audit.date.isin(local)
    audit["equities"] = 0
    for i, day in audit.loc[audit.added, "date"].items():
        frame = load(day)
        active = frame.series.eq("EQ") & frame.volume.gt(0)
        if not active.any() or not frame.date.eq(day).all():
            raise ValueError(f"Unconfirmed equity session {day}")
        audit.at[i, "equities"] = int(active.sum())
    return audit


def archive_day(root, day):
    return parse_archive((root / f"{day:%Y%m%d}.zip").read_bytes(), day)


def calendar_audit(store):
    tri = pd.read_csv(store.raw_dir / "nifty50_tri.csv", parse_dates=["Date"]).Date
    local = store.read("calendar").date
    tri = tri[tri.between(local.min(), local.max())]
    return reconcile(
        local, tri, lambda day: archive_day(store.raw_dir / "equities", day)
    )


def membership(bars, dates, *, lookback=60, size=30, buffer=5):
    """Require a full trailing window. Prefer incumbents within the exit band."""
    if lookback < 1 or size < 1 or buffer < 0:
        raise ValueError("Invalid liquidity settings")
    dates = pd.DatetimeIndex(dates)
    if (
        dates.has_duplicates
        or not dates.is_monotonic_increasing
        or not dates.equals(
            pd.DatetimeIndex(bars.date.unique()).sort_values().as_unit(dates.unit)
        )
    ):
        raise ValueError("Missing, duplicate or unexpected sessions")
    frame = (
        bars[["date", "symbol", "isin", "series", "volume", "turnover"]]
        .sort_values(["date", "symbol", "series"])
        .reset_index(drop=True)
    )
    frame["t2t"] = frame.series.isin(["BE", "BZ", "ST", "SZ"])
    frame["eligible"] = (
        frame.series.eq("EQ")
        & frame["isin"].str.startswith("INE")
        & (frame.volume > 0)
        & (frame.turnover > 0)
        & np.isfinite(frame.turnover)
    )
    valid = frame.loc[frame.eligible].copy()
    if valid.duplicated(["date", "symbol"]).any():
        raise ValueError("Ambiguous EQ symbol on session")
    # A ticker change starts a fresh history. ISIN's issuer prefix survives face-value changes.
    valid["issuer"] = valid["isin"].str[:7]
    score = (
        valid.pivot(index="date", columns=["symbol", "issuer"], values="turnover")
        .reindex(dates)
        .rolling(lookback)
        .median()
    )
    frame["median_turnover"] = np.nan
    frame["rank"] = np.nan
    frame["member"] = False
    previous = set()
    for day, rows in valid.groupby("date", sort=True):
        keys = pd.MultiIndex.from_frame(rows[["symbol", "issuer"]])
        values = score.loc[day].reindex(keys).to_numpy()
        ordered = (
            pd.Series(values, index=rows.index)
            .dropna()
            .sort_values(ascending=False, kind="stable")
        )
        frame.loc[ordered.index, "median_turnover"] = ordered.values
        frame.loc[ordered.index, "rank"] = np.arange(1, len(ordered) + 1)
        candidates = list(
            zip(ordered.index, keys[rows.index.get_indexer(ordered.index)], strict=True)
        )
        chosen = [pair for pair in candidates[: size + buffer] if pair[1] in previous]
        chosen.extend(pair for pair in candidates if pair[1] not in previous)
        chosen = chosen[:size]
        previous = {key for _, key in chosen}
        frame.loc[[idx for idx, _ in chosen], "member"] = True
    return frame
