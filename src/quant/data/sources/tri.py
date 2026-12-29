"""NSE Indices historical total returns, one calendar year per request."""

import time

import pandas as pd
import requests

from quant.data.portal import DataPortal
from quant.metrics.benchmark import read_tri

URL = "https://www.niftyindices.com/BackPage/getTotalReturnIndexString"
PAGE = "https://www.niftyindices.com/reports/historical-data"


def sync_tri(store, start=None, end=None):
    dates = DataPortal(store).calendar().between(start, end)
    if dates.empty:
        raise ValueError("No local sessions for requested TRI range")
    target = store.raw_dir / "nifty50_tri.csv"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    records = []
    with requests.Session() as http:
        http.headers.update({"Referer": PAGE, "User-Agent": "Mozilla/5.0"})
        for year in dates.year.unique():
            window = dates[dates.year == year]
            if records:
                time.sleep(0.5)
            query = (
                "{'name':'NIFTY 50','startDate':'"
                + window[0].strftime("%d-%b-%Y")
                + "','endDate':'"
                + window[-1].strftime("%d-%b-%Y")
                + "','indexName':'NIFTY 50'}"
            )
            try:
                response = http.post(URL, json={"cinfo": query}, timeout=30)
                response.raise_for_status()
                rows = response.json()
            except requests.RequestException as exc:
                raise ValueError(f"TRI request failed in {year}: {exc}") from exc
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"Empty TRI response in {year}")
            records.extend(rows)
    frame = pd.DataFrame(records)
    columns = ["Index Name", "Date", "TotalReturnsIndex"]
    if (
        not set(columns) <= set(frame)
        or not frame["Index Name"].str.upper().eq("NIFTY 50").all()
    ):
        raise ValueError("Unexpected TRI response")
    frame = frame[columns].copy()
    frame["Date"] = pd.to_datetime(frame.Date, format="%d %b %Y")
    frame = frame.sort_values("Date")
    if target.exists():
        old = pd.read_csv(target, parse_dates=["Date"])
        outside = old.loc[~old.Date.between(dates[0], dates[-1])]
        frame = pd.concat([outside, frame]).sort_values("Date")
    try:
        frame.to_csv(tmp, index=False)
        read_tri(tmp, dates)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target
