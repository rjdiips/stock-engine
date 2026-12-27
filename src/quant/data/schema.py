"""Canonical table schemas for the processed data store.

Every table is a flat pandas DataFrame stored as one Parquet file. Column
names, order and dtypes are fixed here so that every loader, check and
consumer agrees on what a table looks like.
"""

from __future__ import annotations

import pandas as pd

# Table name -> ordered canonical columns.
TABLES: dict[str, list[str]] = {
    # Daily stock bars. OHLC is split-adjusted but NOT dividend-adjusted
    # (Yahoo Finance's convention); adj_close is adjusted for splits AND
    # dividends, i.e. a total-return series. Volume is split-adjusted.
    "bars": [
        "symbol",
        "date",
        "open",
        "high",
        "low",
        "close",
        "adj_close",
        "volume",
        "source",
    ],
    # Daily index levels (price indices, e.g. NIFTY 50). No corporate actions.
    "index_bars": ["index", "date", "open", "high", "low", "close", "volume", "source"],
    # Official NSE end-of-day bhavcopy rows: truly raw prices + delivery data.
    "bhavcopy_bars": [
        "symbol",
        "date",
        "series",
        "prev_close",
        "open",
        "high",
        "low",
        "close",
        "last_price",
        "avg_price",
        "volume",
        "turnover_lacs",
        "trades",
        "delivery_qty",
        "delivery_pct",
        "source",
    ],
    # Splits/bonuses ("split", value = ratio, e.g. 2.0 = two shares for one)
    # and dividends ("dividend", value = amount per share).
    "corporate_actions": ["symbol", "ex_date", "type", "value", "source"],
    "instruments": ["symbol", "name", "industry", "series", "isin", "source"],
    "calendar": ["date"],
}

DATE_COLUMNS: dict[str, tuple[str, ...]] = {
    "bars": ("date",),
    "index_bars": ("date",),
    "bhavcopy_bars": ("date",),
    "corporate_actions": ("ex_date",),
    "instruments": (),
    "calendar": ("date",),
}

NUMERIC_COLUMNS: dict[str, tuple[str, ...]] = {
    "bars": ("open", "high", "low", "close", "adj_close", "volume"),
    "index_bars": ("open", "high", "low", "close", "volume"),
    "bhavcopy_bars": (
        "prev_close",
        "open",
        "high",
        "low",
        "close",
        "last_price",
        "avg_price",
        "volume",
        "turnover_lacs",
        "trades",
        "delivery_qty",
        "delivery_pct",
    ),
    "corporate_actions": ("value",),
    "instruments": (),
    "calendar": (),
}


class UnknownTableError(KeyError):
    """Raised when a table name is not part of the canonical schema."""


class SchemaError(ValueError):
    """Raised when a DataFrame does not match a canonical table schema."""


def coerce_table(name: str, df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of ``df`` with canonical columns, order and dtypes.

    Missing optional columns raise ``SchemaError`` so we never silently write
    a half-formed table.
    """

    if name not in TABLES:
        raise UnknownTableError(name)
    columns = TABLES[name]
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise SchemaError(f"table '{name}' is missing columns: {missing}")

    out = df.loc[:, columns].copy()
    for col in DATE_COLUMNS[name]:
        out[col] = (
            pd.to_datetime(out[col])
            .dt.tz_localize(None)
            .dt.normalize()
            .astype("datetime64[ns]")
        )
    for col in NUMERIC_COLUMNS[name]:
        out[col] = pd.to_numeric(out[col], errors="raise").astype("float64")
    for col in columns:
        if col in DATE_COLUMNS[name] or col in NUMERIC_COLUMNS[name]:
            continue
        out[col] = out[col].astype(object).where(out[col].notna(), "").astype(str)
    return out


def empty_table(name: str) -> pd.DataFrame:
    """An empty DataFrame with the canonical columns and dtypes for ``name``."""

    if name not in TABLES:
        raise UnknownTableError(name)
    data: dict[str, pd.Series] = {}
    for col in TABLES[name]:
        if col in DATE_COLUMNS[name]:
            data[col] = pd.Series(dtype="datetime64[ns]")
        elif col in NUMERIC_COLUMNS[name]:
            data[col] = pd.Series(dtype="float64")
        else:
            data[col] = pd.Series(dtype="object")
    return pd.DataFrame(data)
