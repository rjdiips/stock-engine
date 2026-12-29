"""Separate rights claims. Never put a zero-cost entitlement in equity FIFO."""

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256

import pandas as pd

from quant.data.archive import parse_archive

from .costs import ZERO, money


@dataclass(frozen=True)
class Offer:
    parent: str
    ex_date: pd.Timestamp
    numerator: int
    denominator: int
    issue_price: int
    symbol: str = ""
    quote_date: pd.Timestamp | None = None
    close: Decimal = ZERO
    volume: int = 0
    sale_date: pd.Timestamp | None = None
    opening: Decimal = ZERO


@dataclass(frozen=True)
class RightsPlan:
    offers: list[Offer]
    archives: dict[str, str]


@dataclass(frozen=True)
class Claim:
    date: pd.Timestamp
    parent: str
    held: int
    issue_price: int
    qty: int
    symbol: str
    status: str
    intrinsic: Decimal
    value: Decimal
    proceeds: Decimal


def load_rights(store, archive):
    """Join reviewed terms to the verified PIT exceptions and date-checked BE quotes."""
    sessions = pd.DatetimeIndex(store.read("calendar").date)
    hashes = {}
    offers = []
    # parent, ex-date -> full issue price, first quotation, RE ticker and ISIN
    listed = {
        ("RELIANCE", "2020-05-13"): (1257, "2020-05-20", "RIL-RE", "INE002A20018"),
        ("BHARTIARTL", "2021-09-27"): (535, "2021-10-05", "AIRTEL-RE", "INE397D20024"),
    }

    def quote(day, symbol, isin):
        path = archive / f"{day:%Y%m%d}.zip"
        content = path.read_bytes()
        hashes[path.name] = sha256(content).hexdigest()
        bars = parse_archive(content, day)
        matches = bars[
            (bars.symbol == symbol) & (bars["isin"] == isin) & (bars.series == "BE")
        ]
        if len(matches) != 1:
            raise ValueError(f"Missing or ambiguous RE quote {day} {symbol}")
        return matches.iloc[0]

    for event in pd.read_csv(store.root / "exceptions.csv").itertuples():
        if "rights" not in event.subject.lower():
            continue
        key = (event.symbol, event.date)
        day = pd.Timestamp(event.date)
        if day not in sessions:
            raise ValueError(f"Missing rights session {key}")
        if key == ("TATASTEEL", "2018-01-31"):
            offers.extend(
                [
                    Offer(event.symbol, day, 4, 25, 510),
                    Offer(event.symbol, day, 2, 25, 615),
                ]
            )
        elif key in listed:
            price, first, symbol, isin = listed[key]
            first = pd.Timestamp(first)
            if first not in sessions or sessions.get_loc(first) + 1 >= len(sessions):
                raise ValueError(f"Incomplete rights trading window {symbol}")
            sale = sessions[sessions.get_loc(first) + 1]
            mark = quote(first, symbol, isin)
            opening = quote(sale, symbol, isin).open
            denominator = 15 if event.symbol == "RELIANCE" else 14
            offers.append(
                Offer(
                    event.symbol,
                    day,
                    1,
                    denominator,
                    price,
                    symbol,
                    first,
                    money(mark.close),
                    int(mark.volume),
                    sale,
                    money(opening),
                )
            )
        else:
            # No approximation for an unreviewed issue if a new path holds it.
            offers.append(Offer(event.symbol, day, 0, 0, 0))
    if len(set(offers)) != len(offers):
        raise ValueError("Duplicate rights terms")
    return RightsPlan(offers, hashes)


class RightsBook:
    def __init__(self, plan):
        self.events = {}
        for offer in plan.offers if plan else ():
            self.events.setdefault(offer.ex_date, []).append(offer)
        self.active = {}
        self.rows = []

    def before_open(self, day, broker):
        book = broker.book
        for offer in self.events.get(day, ()):
            held = book.quantity(offer.parent)
            if not held:
                continue
            if not offer.denominator:
                raise ValueError(f"Unreviewed held rights issue {offer.parent} {day}")
            qty = held * offer.numerator // offer.denominator
            self.active[offer] = (held, qty)

        for offer, (held, qty) in list(self.active.items()):
            if day != offer.sale_date:
                continue
            if (
                (day, offer.symbol) in broker.cfg.blocked
                or qty > int(offer.volume * broker.cfg.participation)
                or offer.opening <= 0
            ):
                raise ValueError(f"Cannot sell full entitlement {offer.symbol}")
            price = broker.slippage(offer.opening, "sell", qty, offer.volume)
            if price <= 0:
                raise ValueError("Invalid rights execution price")
            fees = broker.costs.charges(day.date(), "sell", money(price * qty))
            flow = book.sell_rights(
                day,
                offer.symbol,
                qty,
                price,
                fees,
                money(abs(offer.opening - price) * qty),
            )
            self.rows.append(
                Claim(
                    day,
                    offer.parent,
                    held,
                    offer.issue_price,
                    qty,
                    offer.symbol,
                    "sold",
                    ZERO,
                    ZERO,
                    flow,
                )
            )
            del self.active[offer]

    def mark(self, day, prices):
        total = ZERO
        for offer, (held, qty) in list(self.active.items()):
            intrinsic = max(ZERO, prices[offer.parent] - offer.issue_price) * qty
            if not offer.symbol or not qty:
                status, value = ("lapse" if qty else "fraction"), ZERO
                del self.active[offer]
            elif day == offer.quote_date:
                if offer.close <= 0 or offer.volume <= 0:
                    raise ValueError(f"Invalid rights mark {offer.symbol}")
                status, value = "quoted", offer.close * qty
            else:
                status, value = "pending", intrinsic
            self.rows.append(
                Claim(
                    day,
                    offer.parent,
                    held,
                    offer.issue_price,
                    qty,
                    offer.symbol,
                    status,
                    intrinsic,
                    value,
                    ZERO,
                )
            )
            total += value
        return total
