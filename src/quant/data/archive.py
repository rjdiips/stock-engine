"""Date-verified NSE cash market archives for the research universe."""

import io
import time
import zipfile

import pandas as pd
import requests

from quant.data.sources.bhavcopy import HEADERS

BASE = "https://nsearchives.nseindia.com/content/"
COLUMNS = [
    "date",
    "isin",
    "symbol",
    "series",
    "open",
    "high",
    "low",
    "close",
    "prev_close",
    "volume",
    "turnover",
]
LEGACY = [
    "TIMESTAMP",
    "ISIN",
    "SYMBOL",
    "SERIES",
    "OPEN",
    "HIGH",
    "LOW",
    "CLOSE",
    "PREVCLOSE",
    "TOTTRDQTY",
    "TOTTRDVAL",
]
UDIFF = [
    "TradDt",
    "ISIN",
    "TckrSymb",
    "SctySrs",
    "OpnPric",
    "HghPric",
    "LwPric",
    "ClsPric",
    "PrvsClsgPric",
    "TtlTradgVol",
    "TtlTrfVal",
]


def archive_url(day):
    if day < pd.Timestamp("2024-07-08"):
        return (
            BASE
            + f"historical/EQUITIES/{day:%Y}/{day.strftime('%b').upper()}/cm{day.strftime('%d%b%Y').upper()}bhav.csv.zip"
        )
    return BASE + f"cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"


def parse_archive(content, day):
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        files = [name for name in z.namelist() if name.lower().endswith(".csv")]
        if len(files) != 1:
            raise ValueError("Expected a single cash-market CSV")
        frame = pd.read_csv(z.open(files[0]), keep_default_na=False, encoding="latin1")
    keys = LEGACY if "TIMESTAMP" in frame else UDIFF
    if not set(keys) <= set(frame):
        raise ValueError("Unexpected bhavcopy columns")
    frame = frame[keys].copy()
    frame.columns = COLUMNS
    dates = frame.date.unique()
    # Some legacy reports (e.g. 13-Jul-20) use a two-digit year.
    formats = ("%d-%b-%Y", "%d-%b-%y") if keys is LEGACY else ("%Y-%m-%d",)
    if len(dates) != 1 or not any(
        pd.to_datetime(dates[0], format=fmt, errors="coerce") == day for fmt in formats
    ):
        raise ValueError(f"Wrong archive date for {day.date()}")
    frame["date"] = day
    for col in ["isin", "symbol", "series"]:
        frame[col] = frame[col].astype(str).str.strip()
    for col in COLUMNS[4:]:
        frame[col] = pd.to_numeric(frame[col], errors="raise")
    return frame


def cache_archives(store, start, end):
    root = store.raw_dir / "equities"
    root.mkdir(parents=True, exist_ok=True)
    dates = store.read("calendar").date
    tri = pd.DatetimeIndex(
        pd.read_csv(store.raw_dir / "nifty50_tri.csv", parse_dates=["Date"]).Date
    )
    local = pd.DatetimeIndex(dates)
    extras = tri.difference(local)
    window = tri.union(local)
    window = window[(window >= pd.Timestamp(start)) & (window <= pd.Timestamp(end))]
    if window.empty or not window.isin(tri).all():
        raise ValueError("Sync TRI over the requested range first")
    failed = []
    with requests.Session() as http:
        http.headers.update(HEADERS)
        for i, day in enumerate(extras.append(window.difference(extras))):
            path = root / f"{day:%Y%m%d}.zip"
            if path.exists():
                continue
            for attempt in range(3):
                time.sleep(0.3 + attempt)
                try:
                    r = http.get(archive_url(day), timeout=15)
                    r.raise_for_status()
                    frame = parse_archive(r.content, day)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_bytes(r.content)
                    tmp.replace(path)
                    if day in extras or i % 50 == 0:
                        print(day.date(), len(frame), flush=True)
                    break
                except (
                    requests.RequestException,
                    ValueError,
                    zipfile.BadZipFile,
                ) as exc:
                    if attempt == 2:
                        print(day.date(), str(exc), flush=True)
                        failed.append(day)
    if failed:
        raise ValueError(f"Unverified dates: {failed}")
