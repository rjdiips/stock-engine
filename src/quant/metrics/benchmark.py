"""Index baselines. Never infer dividends from a price-only index."""

import json

import numpy as np
import pandas as pd


def read_tri(path, dates):
    if path.suffix == ".json":
        payload = json.loads(path.read_text(encoding="utf8"))["d"]
        frame = pd.DataFrame(
            json.loads(payload) if isinstance(payload, str) else payload
        )
    else:
        frame = pd.read_csv(path)
    frame.columns = ["".join(c.lower().split()) for c in frame.columns]
    if "indexname" in frame:
        frame = frame[frame.indexname.str.strip().str.upper() == "NIFTY 50"]
    if "date" not in frame or "totalreturnsindex" not in frame:
        raise ValueError("Expected Date and Total Returns Index in NIFTY 50 file")
    levels = pd.to_numeric(frame.totalreturnsindex.astype(str).str.replace(",", ""))
    iso = frame.date.str.match(r"^\d{4}-")
    levels.index = (
        pd.to_datetime(frame.date, format="ISO8601")
        if iso.all()
        else pd.to_datetime(frame.date, format="mixed", dayfirst=True)
    )
    selected = align(levels, dates)
    span = levels.index[(levels.index >= dates[0]) & (levels.index <= dates[-1])]
    selected.attrs["extra_dates"] = span.difference(dates).strftime("%Y-%m-%d").tolist()
    endpoints = pd.to_datetime(["2024-12-31", "2025-12-31"])
    if endpoints.isin(levels.index).all():
        annual = buy_and_hold(levels.reindex(endpoints), 100000)
        selected.attrs["daily_2025"] = float(annual.iloc[-1] / annual.iloc[0] - 1)
    return selected


def benchmark_info(levels):
    return {
        "extra_dates": levels.attrs.get("extra_dates", []),
        "daily_2025": levels.attrs.get("daily_2025"),
    }


def align(levels, dates):
    if levels.index.has_duplicates:
        raise ValueError("Duplicate benchmark dates")
    selected = levels.reindex(dates).astype(float)
    if not np.isfinite(selected).all() or (selected <= 0).any():
        raise ValueError("Incomplete or invalid benchmark coverage")
    return selected


def buy_and_hold(levels, capital):
    """Frictionless fractional units held from the first evaluation close."""
    return levels * (capital / levels.iloc[0])


def official_baseline():
    """Check monthly compounding against the separately published December 1Y column."""
    from quant.config import REPO_ROOT

    data = pd.read_csv(REPO_ROOT / "configs/benchmarks/nifty50_tri_2025.csv")
    if data.month.tolist() != [f"2025-{i:02}" for i in range(1, 13)]:
        raise ValueError("Incomplete TRI reference year")
    levels = pd.Series([100.0, *(100 * (1 + data.return_pct / 100).cumprod())])
    nav = buy_and_hold(levels, 100000)
    actual = float(nav.iloc[-1] / nav.iloc[0] - 1)
    return {
        "published": 0.1188,
        "computed": actual,
        "error_bps": (actual - 0.1188) * 10000,
        "nav": nav.tolist(),
        "source": data.source.iloc[-1],
    }
