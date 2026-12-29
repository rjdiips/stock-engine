"""Offline checks for the sealed M5 registration. No market data or runner."""

import json
import math
from datetime import date
from hashlib import sha256

from quant.config import REPO_ROOT

RECORD = REPO_ROOT / "configs/experiments/m5-holdout.json"
DIGEST = "9da929338fae422f0d43e5b85ace4d5a6d669bd4429c394245bfe45270ba30fe"
FAMILY = frozenset(
    {
        "low_volatility",
        "inverse_volatility",
        "vol_target",
        "breadth",
        "retain_positions",
    }
)


def guard_family(strategy, end):
    """Ordinary named experiments may only replay development history."""
    if strategy in FAMILY and (type(end) is not date or end >= date(2022, 1, 1)):
        raise ValueError(
            "M5 family holdout is sealed. No ordinary backtest is permitted."
        )


def text_digest(path):
    # Ignore checkout-specific CRLF conversion. All other edits change the lock.
    return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def verify(path=RECORD, *, development=False):
    if text_digest(path) != DIGEST:
        raise ValueError("M5 registration digest mismatch")
    record = json.loads(path.read_text(encoding="utf8"))
    for file, expected in record["frozen_text_sha256"].items():
        if text_digest(REPO_ROOT / file) != expected:
            raise ValueError(f"Frozen input changed: {file}")
    if development:
        for file, expected in record["development_sha256"].items():
            if sha256((REPO_ROOT / file).read_bytes()).hexdigest() != expected:
                raise ValueError(f"Development evidence changed: {file}")
    return record


def classify_primary(net_return, net_sharpe, sharpe_gap):
    """Pure Stage 4 rule for validated, unrounded EXP-012 metrics only."""
    rule = verify()["stage4"]
    if not all(
        isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
        for x in (net_return, net_sharpe, sharpe_gap)
    ):
        return "invalid"
    if (
        net_return <= rule["net_return_must_exceed"]
        or net_sharpe < rule["min_net_sharpe"]
        or sharpe_gap < rule["min_sharpe_gap"]
    ):
        return "reject_family"
    return "pass"


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--development",
        action="store_true",
        help="also verify archived M5 development results",
    )
    record = verify(development=parser.parse_args().development)
    print(
        f"{record['id']} verified. Registered status: {record['status']}. No holdout accessed."
    )
