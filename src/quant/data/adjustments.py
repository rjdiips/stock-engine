"""Convert vendor snapshot units to historical execution or signal units.

The low-level total-return helpers use the supplied adj_close as-is.
Only the portal reconstructs the adjustment visible at a historical cutoff.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

__all__ = [
    "add_returns",
    "future_split_factor",
    "historical_bars",
    "to_total_return",
    "total_return_factor",
]

OHLC = ("open", "high", "low", "close")


def total_return_factor(bars: pd.DataFrame) -> pd.Series:
    """``adj_close / close`` for each row (aligned to ``bars.index``)."""

    if bars.empty:
        return pd.Series(dtype="float64", index=bars.index)
    return (bars["adj_close"] / bars["close"]).astype("float64")


def to_total_return(bars: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of ``bars`` with OHLC scaled to total-return prices.

    ``close`` becomes the total-return close (equal to ``adj_close``); volume
    is left untouched. Row order and index are preserved.
    """

    out = bars.copy()
    if out.empty:
        return out
    factor = total_return_factor(out)
    for col in OHLC:
        out[col] = out[col].astype("float64") * factor
    out["adj_close"] = out["close"]
    return out


def add_returns(bars: pd.DataFrame, *, price_col: str = "adj_close") -> pd.DataFrame:
    """Add a ``return`` column (simple daily return) to a single-symbol bar frame."""

    out = bars.copy()
    out["return"] = out[price_col].pct_change(fill_method=None)
    return out


def future_split_factor(
    frame: pd.DataFrame, actions: pd.DataFrame | None, entity_col: str = "symbol"
) -> np.ndarray:
    """Product of split ratios with ex-date strictly after each row's date.

    Converts a raw bhavcopy price into Yahoo's split-adjusted units: raw / factor
    (and raw volume into split-adjusted volume: raw * factor).
    """

    factors = np.ones(len(frame), dtype="float64")
    if actions is None or actions.empty or frame.empty:
        return factors
    splits = actions.loc[actions["type"] == "split"]
    if splits.empty:
        return factors
    dates = frame["date"].to_numpy(dtype="datetime64[ns]")
    entities = frame[entity_col].to_numpy()
    for symbol, grp in splits.sort_values(["symbol", "ex_date"]).groupby("symbol"):
        mask = entities == symbol
        if not mask.any():
            continue
        grp = grp.sort_values("ex_date")
        ex_dates = grp["ex_date"].to_numpy(dtype="datetime64[ns]")
        ratios = grp["value"].to_numpy(dtype="float64")
        suffix = np.ones(len(ratios) + 1, dtype="float64")
        suffix[:-1] = np.cumprod(ratios[::-1])[::-1]
        pos = np.searchsorted(ex_dates, dates[mask], side="right")
        factors[mask] = suffix[pos]
    return factors


def historical_bars(
    bars: pd.DataFrame, actions: pd.DataFrame, *, adjusted: bool
) -> pd.DataFrame:
    """Input includes all history through query end. Only undo vendor units
    with later splits. Rebuild dividend factors from visible events exclusively.
    """
    out = bars.sort_values(["symbol", "date"]).reset_index(drop=True)
    if out.empty:
        return out
    splits = future_split_factor(out, actions)
    # Signal prices and volumes use each symbol's last visible share units.
    anchor = pd.Series(splits).groupby(out.symbol).transform("last")
    dividends = (
        actions.loc[actions.type == "dividend"]
        .groupby(["symbol", "ex_date"])
        .value.sum()
    )
    cash = dividends.reindex(
        pd.MultiIndex.from_frame(out[["symbol", "date"]]), fill_value=0
    ).to_numpy()
    previous = out.groupby("symbol").close.shift()
    # Ex-date cash scales strictly earlier prices, never the ex-date itself.
    step = (1 - cash / previous).fillna(1)
    if (step <= 0).any():
        raise ValueError("Dividend exceeds previous close")
    factors = step.groupby(out.symbol).shift(-1, fill_value=1)
    factors = factors.iloc[::-1].groupby(out.symbol).cumprod().iloc[::-1]
    out["adj_close"] = out.close * anchor * factors
    scale = anchor * factors if adjusted else splits
    for col in OHLC:
        out[col] = out[col] * scale
    out["volume"] = out.volume / (anchor if adjusted else splits)
    return out
