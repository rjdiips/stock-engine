"""Project configuration: repository paths and TOML config loading."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data"
DEFAULT_CONFIG_FILE = REPO_ROOT / "configs" / "data.toml"
DEFAULT_EVENTS_FILE = REPO_ROOT / "configs" / "data_events.toml"
DEFAULT_REPORT_FILE = REPO_ROOT / "reports" / "data_quality.md"


class ConfigError(ValueError):
    """Raised when a configuration file is missing fields or has bad values."""


@dataclass(frozen=True)
class UniverseConfig:
    """The stock universe a data sync downloads.

    ``survivorship_bias`` is True when the universe is a *current* index
    snapshot applied backwards in time. That is known to be biased; the flag
    exists so every report can say so out loud.
    """

    name: str
    file: Path
    as_of: date
    survivorship_bias: bool


@dataclass(frozen=True)
class DataConfig:
    """Settings for ``quant data sync`` (see ``configs/data.toml``)."""

    start: date
    end: date | None
    universe: UniverseConfig
    indices: dict[str, str]
    bhavcopy_lookback_sessions: int


def _require(section: dict, key: str, where: str):
    if key not in section:
        raise ConfigError(f"missing required key '{key}' in [{where}]")
    return section[key]


def load_data_config(path: Path | str | None = None) -> DataConfig:
    """Load and validate the data-sync configuration.

    Relative paths inside the config are resolved against the repository root,
    so the file works no matter which directory the command runs from.
    """

    config_path = Path(path) if path is not None else DEFAULT_CONFIG_FILE
    try:
        with config_path.open("rb") as fh:
            raw = tomllib.load(fh)
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {config_path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {config_path}: {exc}") from exc

    history = raw.get("history", {})
    universe_raw = raw.get("universe", {})
    indices = raw.get("indices", {})
    bhavcopy = raw.get("bhavcopy", {})

    try:
        start = date.fromisoformat(_require(history, "start", "history"))
        end_raw = history.get("end")
        end = date.fromisoformat(end_raw) if end_raw else None

        universe_file = Path(_require(universe_raw, "file", "universe"))
        if not universe_file.is_absolute():
            universe_file = REPO_ROOT / universe_file
        universe = UniverseConfig(
            name=str(_require(universe_raw, "name", "universe")),
            file=universe_file,
            as_of=date.fromisoformat(_require(universe_raw, "as_of", "universe")),
            survivorship_bias=bool(universe_raw.get("survivorship_bias", True)),
        )
        if not universe.file.exists():
            raise ConfigError(f"universe file not found: {universe.file}")

        if not indices:
            raise ConfigError(
                "missing required section [indices] with at least one index"
            )
        indices_clean = {str(k): str(v) for k, v in indices.items()}

        lookback = int(bhavcopy.get("lookback_sessions", 20))
        if lookback < 0:
            raise ConfigError("bhavcopy.lookback_sessions must be >= 0")
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ConfigError):
            raise
        raise ConfigError(f"invalid value in {config_path}: {exc}") from exc

    if not (date(1990, 1, 1) <= start <= date.today()):
        raise ConfigError("history.start must be between 1990-01-01 and today")

    return DataConfig(
        start=start,
        end=end,
        universe=universe,
        indices=indices_clean,
        bhavcopy_lookback_sessions=lookback,
    )
