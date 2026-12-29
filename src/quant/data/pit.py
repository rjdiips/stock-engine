"""Build a separate execution store from date-verified NSE equity reports."""

import json
import re
from pathlib import Path

import pandas as pd
import requests

from .adjustments import OHLC, future_split_factor, historical_bars
from .archive import cache_archives
from .schema import TABLES, coerce_table
from .sources.bhavcopy import HEADERS
from .store import ParquetStore
from .universe import archive_day, calendar_audit, membership


def actions_for(bars, records):
    """Map revised exchange tickers to the historical issuer at the ex-date."""
    lookup = bars[["date", "symbol", "isin"]].copy()
    lookup["issuer"] = lookup["isin"].str[:7]
    records = records.copy()
    records["date"] = pd.to_datetime(records.exDate, format="%d-%b-%Y")
    records["issuer"] = records["isin"].str[:7]
    events = []
    other = []
    for a in (
        records.rename(columns={"symbol": "ticker"})
        .merge(lookup, on=["date", "issuer"])
        .itertuples()
    ):
        subject = a.subject.strip().lower()
        ratio = 1.0
        bonus = re.search(r"bonus\s*[-:]?\s*(\d+)\s*:\s*(\d+)", subject)
        split = re.search(
            r"fro?m r[se]\.?\s*(\d+(?:\.\d+)?).*?to r[se]\.?\s*(\d+(?:\.\d+)?)", subject
        )
        if bonus:
            ratio = 1 + float(bonus[1]) / float(bonus[2])
        # Bonus shares and a face-value change can take effect together.
        if split:
            ratio *= float(split[1]) / float(split[2])
        if ("bonus" in subject and not bonus) or (
            re.search(r"spli?t|sub.division", subject) and not split
        ):
            raise ValueError(f"Unparsed split {a.symbol} {subject}")
        if ratio != 1:
            events.append((a.symbol, a.date, "split", ratio, "nse_actions"))
        if re.search(r"\bdiv(?:i?dend)?\b", subject):
            # An inclusive total already contains the special component.
            payout = subject.partition("including")[0]
            amounts = re.findall(
                r"(\d+(?:\.\d+)?)\s*(?:/-)?\s*(?:per(?:\s+(?:eq\s+)?sh|$)|(?=plus\s+special\s+div))",
                payout,
            )
            if not amounts:
                amounts = re.findall(r"(?:rs|re)\s*(\d+(?:\.\d+)?)\s*/-$", subject)
            if not amounts:
                raise ValueError(f"Unparsed dividend {a.symbol} {subject}")
            events.append(
                (
                    a.symbol,
                    a.date,
                    "dividend",
                    sum(map(float, amounts)) / ratio,
                    "nse_actions",
                )
            )
        if re.search("rights|arrangement|merger|spin.off", subject):
            other.append((a.symbol, a.date, subject))
    events = pd.DataFrame(events, columns=TABLES["corporate_actions"]).drop_duplicates()
    if events.duplicated(["symbol", "ex_date", "type"]).any():
        raise ValueError("Conflicting corporate actions, review source")
    return coerce_table("corporate_actions", events), pd.DataFrame(
        other, columns=["symbol", "date", "subject"]
    )


def normalise_bars(bars, events):
    """Encode exchange units once for the existing point-in-time portal."""
    bars = bars.copy()
    events = events.copy()
    factors = future_split_factor(bars, events)
    for col in OHLC:
        bars[col] = bars[col] / factors
    bars["volume"] = bars.volume * factors
    div = events["type"] == "dividend"
    if div.any():
        events.loc[div, "value"] /= future_split_factor(
            events.loc[div].rename(columns={"ex_date": "date"}), events
        )
    bars["source"] = "nse_archive"
    bars = bars.sort_values(["symbol", "date"]).reset_index(drop=True)
    bars["adj_close"] = historical_bars(bars, events, adjusted=True).close
    return bars, events


def fetch_actions(root, year):
    path = root / f"actions-{year}.json"
    if not path.exists():
        url = f"https://www.nseindia.com/api/corporates-corporateActions?index=equities&from_date=01-01-{year}&to_date=31-12-{year}"
        response = requests.get(url, headers=HEADERS, timeout=30)
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"Missing corporate actions {year}")
        path.write_bytes(response.content)
    return pd.read_json(path)


class PITStore(ParquetStore):
    """Execution panels may include former members. Only the daily roster is investable."""

    def __init__(self, root):
        super().__init__(root)
        members = pd.read_parquet(
            self.root / "membership.parquet", columns=["date", "symbol", "member"]
        )
        self.rosters = {
            day: tuple(sorted(g.loc[g.member, "symbol"]))
            for day, g in members.groupby("date")
        }

    def universe_on(self, day, prices):
        if day not in self.rosters:
            raise ValueError(f"No universe on {day}")
        symbols = self.rosters[day]
        if not set(symbols) <= prices.keys():
            raise ValueError(f"Missing execution data on {day}")
        return symbols

    def verify(self):
        manifest = json.loads((self.root / "pit.json").read_text())
        if manifest["checksums"] != fingerprint(self):
            raise ValueError("PIT snapshot changed. Rebuild before using it.")
        return manifest


def fingerprint(store):
    from hashlib import sha256

    result = store.checksums()
    for name in [
        "membership.parquet",
        "raw/nifty50_tri.csv",
        "exceptions.csv",
        "calendar_audit.csv",
    ]:
        result[name] = sha256((store.root / name).read_bytes()).hexdigest()
    return result


def build_pit(store, start, end, destination, *, lookback=60, size=30, buffer=5):
    from tempfile import TemporaryDirectory

    import numpy as np

    from .portal import DataPortal

    destination = Path(destination)
    if destination.exists():
        raise ValueError(f"Use a new PIT destination: {destination}")
    cache_archives(store, start, end)
    root = store.raw_dir / "equities"
    audit = calendar_audit(store)
    dates = pd.DatetimeIndex(
        audit.loc[audit.date.between(pd.Timestamp(start), pd.Timestamp(end)), "date"]
    )
    market = pd.concat([archive_day(root, day) for day in dates], ignore_index=True)
    roster = membership(market, dates, lookback=lookback, size=size, buffer=buffer)
    active = roster[roster.member]
    if active.empty:
        raise ValueError("No eligible sessions after liquidity warm-up")
    # Trim the execution panel only AFTER computing every historical decision.
    bars = market.loc[
        market.symbol.isin(active.symbol) & market.series.isin(["EQ", "BE", "BZ"])
    ].copy()
    if (
        bars.duplicated(["date", "symbol"]).any()
        or bars.groupby("symbol")["isin"]
        .apply(lambda x: x.str[:7].nunique())
        .gt(1)
        .any()
    ):
        raise ValueError("Ambiguous issuer history")
    if not (
        np.isfinite(bars[list(OHLC)]).all().all()
        and (bars.low > 0).all()
        and (bars.high >= bars[["open", "close"]].max(axis=1)).all()
        and (bars.low <= bars[["open", "close"]].min(axis=1)).all()
    ):
        raise ValueError("Invalid execution OHLC")
    records = pd.concat([fetch_actions(root, y) for y in dates.year.unique()])
    actions, other = actions_for(bars, records)
    scaled, events = normalise_bars(bars, actions)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as stage:
        path = Path(stage) / "snapshot"
        path.mkdir()
        roster.to_parquet(path / "membership.parquet", index=False)
        audit.to_csv(path / "calendar_audit.csv", index=False)
        other.to_csv(path / "exceptions.csv", index=False)
        pit = PITStore(path)
        pit.raw_dir.mkdir()
        tri = "nifty50_tri.csv"
        (pit.raw_dir / tri).write_bytes((store.raw_dir / tri).read_bytes())
        pit.write("calendar", pd.DataFrame({"date": dates}))
        pit.write("bars", scaled)
        pit.write("corporate_actions", events)
        recovered = DataPortal(pit).bars()
        fields = [*OHLC, "volume"]
        if not np.allclose(
            recovered[fields], bars.sort_values(["symbol", "date"])[fields], rtol=1e-10
        ):
            raise ValueError("Historical share units failed to reconcile")
        manifest = {
            "start": str(dates[0].date()),
            "end": str(dates[-1].date()),
            "sessions": len(dates),
            "lookback": lookback,
            "size": size,
            "buffer": buffer,
            "candidates": int(roster.loc[roster.eligible, "symbol"].nunique()),
            "members": int(active.symbol.nunique()),
            "actions": len(events),
            "unmodelled": len(other),
            "added_sessions": int(audit.added.sum()),
            "checksums": fingerprint(pit),
        }
        (path / "pit.json").write_text(json.dumps(manifest, indent=2))
        path.rename(destination)
    return manifest
