"""Effective-dated cash equity delivery fees, in rupees."""

import tomllib
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from quant.config import REPO_ROOT

DEFAULT_COSTS = REPO_ROOT / "configs/costs/nse_delivery.toml"
ZERO = Decimal("0.00")


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Charges:
    brokerage: Decimal = ZERO
    stt: Decimal = ZERO
    exchange: Decimal = ZERO
    ipft: Decimal = ZERO
    sebi: Decimal = ZERO
    stamp: Decimal = ZERO
    gst: Decimal = ZERO
    dp: Decimal = ZERO

    @property
    def total(self):
        return sum(vars(self).values(), ZERO)


@dataclass(frozen=True)
class CostModel:
    periods: tuple

    @classmethod
    def load(cls, path=DEFAULT_COSTS):
        with Path(path).open("rb") as f:
            cfg = tomllib.load(f, parse_float=Decimal)
        periods = []
        for row in cfg.pop("period"):
            rates = cfg | row
            start = rates["start"]
            if type(start) is not date or (periods and start <= periods[-1][0]):
                raise ValueError("Fee dates must increase")
            for key in (
                "brokerage",
                "stt",
                "exchange",
                "ipft",
                "sebi",
                "stamp",
                "gst",
                "dp_including_gst",
            ):
                rate = Decimal(rates[key])
                if not rate.is_finite() or rate < 0:
                    raise ValueError(f"Invalid {key}")
                rates[key] = rate
            periods.append((start, rates))
        return cls(tuple(periods))

    def charges(
        self, day: date, side: str, gross: Decimal, *, dp_paid=False
    ) -> Charges:
        if side not in ("buy", "sell") or gross < 0:
            raise ValueError("Expected buy or sell and non-negative turnover")
        r = next(
            (rates for start, rates in reversed(self.periods) if start <= day), None
        )
        if r is None:
            raise ValueError(f"No cost schedule covers {day}")
        brokerage = money(gross * r["brokerage"])
        exchange = money(gross * r["exchange"])
        ipft = money(gross * r["ipft"])
        sebi = money(gross * r["sebi"])
        return Charges(
            brokerage,
            money(gross * r["stt"]),
            exchange,
            ipft,
            sebi,
            money(gross * r["stamp"]) if side == "buy" else ZERO,
            money((brokerage + exchange + ipft + sebi) * r["gst"]),
            money(r["dp_including_gst"]) if side == "sell" and not dp_paid else ZERO,
        )
