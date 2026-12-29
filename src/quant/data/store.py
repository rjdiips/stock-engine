"""Parquet-backed data store.

Layout under the data directory (gitignored, rebuildable):

    data/processed/<table>.parquet   canonical tables (see quant.data.schema)
    data/raw/...                     untouched downloads kept for audit
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pandas as pd

from quant.data.schema import TABLES, UnknownTableError, coerce_table

__all__ = ["ParquetStore", "TableMissingError", "UnknownTableError"]


class TableMissingError(FileNotFoundError):
    """Raised when a requested table has not been written yet."""


class ParquetStore:
    """Reads and writes canonical tables as Parquet files.

    Read results are cached in memory; treat returned DataFrames as read-only
    (call ``.copy()`` before modifying). Writes are atomic: a temporary file is
    fully written and then swapped into place.
    """

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.processed_dir = self.root / "processed"
        self.raw_dir = self.root / "raw"
        self._cache: dict[str, pd.DataFrame] = {}

    def _check_name(self, name: str) -> None:
        if name not in TABLES:
            raise UnknownTableError(name)

    def table_path(self, name: str) -> Path:
        self._check_name(name)
        return self.processed_dir / f"{name}.parquet"

    def exists(self, name: str) -> bool:
        return self.table_path(name).exists()

    def write(self, name: str, df: pd.DataFrame) -> None:
        """Validate, coerce and atomically write ``df`` as table ``name``."""

        frame = coerce_table(name, df)
        self.processed_dir.mkdir(parents=True, exist_ok=True)
        final = self.table_path(name)
        tmp = final.with_suffix(".parquet.tmp")
        frame.to_parquet(tmp, index=False)
        os.replace(tmp, final)
        self._cache.pop(name, None)

    def read(self, name: str, *, use_cache: bool = True) -> pd.DataFrame:
        if use_cache and name in self._cache:
            return self._cache[name]
        path = self.table_path(name)
        if not path.exists():
            raise TableMissingError(
                f"table '{name}' not found at {path}. Run `quant data sync` first."
            )
        frame = pd.read_parquet(path)
        # Parquet round-trips datetimes as datetime64[us] with pandas 3; the
        # canonical dtype is datetime64[ns] like everything else in pandas.
        for col in frame.columns:
            if pd.api.types.is_datetime64_any_dtype(frame[col]):
                frame[col] = frame[col].astype("datetime64[ns]")
        if use_cache:
            self._cache[name] = frame
        return frame

    def universe_on(self, day, prices):
        """Legacy snapshot exposes every observed name."""
        return tuple(sorted(prices))

    def clear_cache(self) -> None:
        self._cache.clear()

    def tables(self) -> list[str]:
        """Names of tables that currently exist on disk."""

        return [name for name in TABLES if self.exists(name)]

    def checksums(self) -> dict[str, str]:
        """SHA-256 of each existing table file (used in run manifests)."""

        result: dict[str, str] = {}
        for name in self.tables():
            digest = hashlib.sha256()
            with self.table_path(name).open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            result[name] = digest.hexdigest()
        return result
