from __future__ import annotations

import pandas as pd
import pytest

from builders import build_clean_store, make_bars
from quant.data.schema import (
    TABLES,
    SchemaError,
    UnknownTableError,
    coerce_table,
    empty_table,
)
from quant.data.store import ParquetStore, TableMissingError


def test_write_read_roundtrip_and_dtypes(tmp_path):
    store = ParquetStore(tmp_path)
    bars = make_bars("AAA")
    store.write("bars", bars)
    assert store.exists("bars")
    loaded = store.read("bars")
    assert list(loaded.columns) == TABLES["bars"]
    assert loaded["date"].dtype == "datetime64[ns]"
    for col in ("open", "high", "low", "close", "adj_close", "volume"):
        assert loaded[col].dtype == "float64"
    assert list(loaded["symbol"]) == ["AAA"] * len(bars)
    pd.testing.assert_frame_equal(loaded, coerce_table("bars", bars))


def test_coerce_table_reorders_and_ignores_extra_columns():
    bars = make_bars("AAA")
    shuffled = bars[list(reversed(bars.columns))].assign(extra="drop me")
    coerced = coerce_table("bars", shuffled)
    assert list(coerced.columns) == TABLES["bars"]
    assert "extra" not in coerced.columns


def test_coerce_table_raises_on_missing_columns():
    bars = make_bars("AAA").drop(columns=["adj_close"])
    with pytest.raises(SchemaError):
        coerce_table("bars", bars)


def test_unknown_and_missing_tables(tmp_path):
    store = ParquetStore(tmp_path)
    with pytest.raises(UnknownTableError):
        store.write("not_a_table", pd.DataFrame())
    with pytest.raises(UnknownTableError):
        store.read("not_a_table")
    with pytest.raises(TableMissingError):
        store.read("bars")
    assert store.tables() == []


def test_write_is_atomic_and_invalidates_cache(tmp_path):
    store = ParquetStore(tmp_path)
    store.write("bars", make_bars("AAA", start=100.0))
    first = store.read("bars")
    assert first["close"].iloc[0] == pytest.approx(100.0)

    store.write("bars", make_bars("AAA", start=200.0))
    second = store.read("bars")
    assert second["close"].iloc[0] == pytest.approx(200.0)
    # No leftover temp files and only one parquet for the table.
    files = sorted(p.name for p in (tmp_path / "processed").iterdir())
    assert files == ["bars.parquet"]


def test_failed_write_does_not_replace_existing_table(tmp_path):
    store = ParquetStore(tmp_path)
    store.write("bars", make_bars("AAA", start=100.0))
    with pytest.raises(SchemaError):
        store.write("bars", make_bars("AAA").drop(columns=["volume"]))
    assert store.read("bars")["close"].iloc[0] == pytest.approx(100.0)


def test_empty_table_has_canonical_columns_and_can_roundtrip(tmp_path):
    store = ParquetStore(tmp_path)
    empty = empty_table("corporate_actions")
    assert list(empty.columns) == TABLES["corporate_actions"]
    store.write("corporate_actions", empty)
    loaded = store.read("corporate_actions")
    assert loaded.empty
    assert list(loaded.columns) == TABLES["corporate_actions"]


def test_checksums_change_with_content(tmp_path):
    store = build_clean_store(tmp_path)
    sums = store.checksums()
    assert set(sums) == set(store.tables())
    assert all(len(v) == 64 for v in sums.values())
    store.write("calendar", pd.DataFrame({"date": pd.to_datetime(["2024-01-01"])}))
    assert store.checksums()["calendar"] != sums["calendar"]
    assert store.checksums()["bars"] == sums["bars"]
