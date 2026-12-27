"""Price adjustment helpers.

Vocabulary (see docs/GLOSSARY.md):

- *raw* OHLC in our store is split-adjusted but not dividend-adjusted
  (Yahoo Finance's convention). Splits/bonuses are already baked in, so a 1:1
  bonus does not show up as a fake 50% crash.
- ``adj_close`` is adjusted for splits AND dividends: a total-return series.
- The **total-return factor** is ``adj_close / close``. Multiplying raw OHLC by
  this factor converts it to the total-return price space used for signals and
  returns.

Caveat: the factor is computed from the whole history (adjusted to the data
snapshot date). For any earlier ``as_of`` date, later dividends only multiply
the entire past series by a constant, so *ratios and returns* are unaffected;
only absolute price thresholds would differ. This is documented in
``DataPortal``.
"""

from __future__ import annotations

import pandas as pd

__all__ = ["total_return_factor", "to_total_return", "add_returns"]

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
