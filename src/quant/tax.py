"""Ex-post Indian listed-equity tax scenario. No effect on execution."""

import tomllib
from collections import defaultdict
from decimal import Decimal

import pandas as pd

from quant.config import REPO_ROOT
from quant.engine.costs import ZERO, money


def load_policy(path=REPO_ROOT / "configs/tax.toml"):
    with path.open("rb") as file:
        return tomllib.load(file, parse_float=Decimal)


def estimate(disposals, policy=None):
    policy = load_policy() if policy is None else policy
    grouped = defaultdict(lambda: {"short": ZERO, "long": ZERO})
    for d in disposals:
        fy = d.sold.year - int(d.sold.month < 4)
        kind = "long" if d.sold > d.opened + pd.DateOffset(years=1) else "short"
        grouped[fy][kind] += d.pnl + d.stt
    rows = []
    for fy, profits in sorted(grouped.items()):
        st, lt = profits["short"], profits["long"]
        taxable_lt = max(ZERO, lt + min(ZERO, st) - policy["long_exemption"])
        tax = money(
            (max(ZERO, st) * policy["short_rate"] + taxable_lt * policy["long_rate"])
            * (1 + policy["cess"])
        )
        rows.append(
            {"fy": fy, "short": float(st), "long": float(lt), "tax": float(tax)}
        )
    return rows
