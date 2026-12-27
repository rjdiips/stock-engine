from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from quant.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_EVENTS_FILE,
    ConfigError,
    load_data_config,
)
from quant.data.quality import load_reviewed_events
from quant.data.sync import load_universe_instruments


# ---------------------------------------------------------------------- repository config


def test_repo_config_loads_and_is_sane():
    cfg = load_data_config()
    assert cfg.start == date(2015, 1, 1)
    assert cfg.end is None
    assert cfg.universe.name == "nifty50"
    assert cfg.universe.as_of == date(2026, 12, 28)
    assert cfg.universe.survivorship_bias is True
    assert cfg.universe.file.exists()
    assert cfg.indices == {"NIFTY50": "^NSEI", "NIFTY500": "^CRSLDX"}
    assert cfg.bhavcopy_lookback_sessions == 20
    assert DEFAULT_CONFIG_FILE.exists()


def test_repo_universe_snapshot_is_clean():
    cfg = load_data_config()
    instruments = load_universe_instruments(cfg.universe.file)
    assert len(instruments) == 50
    assert instruments["symbol"].is_unique
    assert {"RELIANCE", "TCS", "HDFCBANK", "INFY"} <= set(instruments["symbol"])
    assert set(instruments["series"]) == {"EQ"}
    assert instruments["isin"].str.len().eq(12).all()
    assert instruments["name"].str.len().gt(0).all()


def test_repo_events_file_loads():
    events = load_reviewed_events(DEFAULT_EVENTS_FILE)
    assert len(events) == 3
    assert list(events.columns) == ["symbol", "date", "kind", "note"]
    assert set(events["symbol"]) == {"ADANIENT", "TMPV"}
    assert events["date"].dtype == "datetime64[ns]"
    assert all(note for note in events["note"])


# ---------------------------------------------------------------------- validation errors


def _minimal_toml(tmp_path: Path, **overrides: str) -> Path:
    universe = tmp_path / "u.csv"
    if not universe.exists():
        universe.write_text(
            "Company Name,Industry,Symbol,Series,ISIN Code\nAlpha,Test,AAA,EQ,INE000A01001\n",
            encoding="utf-8",
        )
    values = {
        "start": "2020-01-01",
        "file": str(universe).replace("\\", "/"),
        "as_of": "2024-01-01",
        "indices": '[indices]\nNIFTY50 = "^NSEI"\n',
    }
    values.update(overrides)
    text = (
        f'[history]\nstart = "{values["start"]}"\n\n'
        f'[universe]\nname = "test"\nfile = "{values["file"]}"\nas_of = "{values["as_of"]}"\n'
        "survivorship_bias = true\n\n" + values["indices"]
    )
    path = tmp_path / "data.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_valid_minimal_config_uses_defaults(tmp_path):
    cfg = load_data_config(_minimal_toml(tmp_path))
    assert cfg.start == date(2020, 1, 1)
    assert cfg.bhavcopy_lookback_sessions == 20
    assert cfg.universe.survivorship_bias is True


def test_missing_config_file_raises(tmp_path):
    with pytest.raises(ConfigError):
        load_data_config(tmp_path / "does-not-exist.toml")


def test_missing_keys_and_bad_values_raise(tmp_path):
    with pytest.raises(ConfigError):
        load_data_config(_minimal_toml(tmp_path, indices=""))
    with pytest.raises(ConfigError):
        load_data_config(_minimal_toml(tmp_path, start="not-a-date"))
    with pytest.raises(ConfigError):
        load_data_config(
            _minimal_toml(
                tmp_path, file=str(tmp_path / "missing.csv").replace("\\", "/")
            )
        )
    with pytest.raises(ConfigError):
        load_data_config(_minimal_toml(tmp_path, start="1980-01-01"))

    bad_toml = tmp_path / "bad.toml"
    bad_toml.write_text("not = [valid toml", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_data_config(bad_toml)


def test_universe_loader_rejects_duplicates_and_missing_columns(tmp_path):
    dup = tmp_path / "dup.csv"
    dup.write_text(
        "Company Name,Industry,Symbol,Series,ISIN Code\n"
        "Alpha,Test,AAA,EQ,INE000A01001\nBeta,Test,AAA,EQ,INE000B01002\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_universe_instruments(dup)

    missing_cols = tmp_path / "missing.csv"
    missing_cols.write_text("Symbol,Series\nAAA,EQ\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_universe_instruments(missing_cols)
