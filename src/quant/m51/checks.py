"""Independent checks on recorded economics before publishing a book."""

from collections import defaultdict, deque
from fractions import Fraction

from quant.engine.broker import OpenPriceSlippage
from quant.engine.costs import ZERO, Charges, money


def verify_disposals(book, costs):
    splits = defaultdict(list)
    entries = defaultdict(list)
    for row in book.splits:
        splits[row.date].append(row)
    for row in book.ledger:
        entries[row.date].append(row)
    closed = iter(book.closed)
    queues = defaultdict(deque)
    for d in book.daily:
        for event in splits[d.date]:
            for lot in queues[event.symbol]:
                lot[1] *= Fraction(event.after, event.before)
        fees = ZERO
        turnover = ZERO
        for e in entries[d.date]:
            side = "sell" if e.side == "rights_sale" else e.side
            expected = (
                Charges()
                if side == "dividend"
                else costs.charges(e.date.date(), side, e.gross)
            )
            if expected != e.fees:
                raise ValueError("Incorrect ledger fees")
            fees += expected.total
            if side != "dividend":
                turnover += e.gross
            if e.side == "buy":
                queues[e.symbol].append(
                    [d.date, Fraction(e.qty), e.gross + expected.total]
                )
            elif e.side == "sell":
                remaining = Fraction(e.qty)
                received = ZERO
                while remaining:
                    queue = queues[e.symbol]
                    row = next(closed, None)
                    if row is None or not queue:
                        raise ValueError("Missing FIFO disposal")
                    opened, units, basis = queue[0]
                    sold = min(remaining, units)
                    fraction = sold / units
                    debit = money(basis * fraction.numerator / fraction.denominator)
                    if (row.symbol, row.opened, row.sold, row.basis, row.pnl) != (
                        e.symbol,
                        opened,
                        d.date,
                        debit,
                        row.proceeds - debit,
                    ) or abs(Fraction(row.qty) - sold) > Fraction(1, 10**18):
                        raise ValueError("FIFO mismatch")
                    received += row.proceeds
                    remaining -= sold
                    if units == sold:
                        queue.popleft()
                    else:
                        queue[0] = [opened, units - sold, basis - debit]
                if received != e.net_cash_flow:
                    raise ValueError("Incorrect FIFO proceeds")
        if fees != d.fees or turnover != d.turnover:
            raise ValueError("Incorrect daily fees or turnover")
    if next(closed, None) is not None:
        raise ValueError("Unexpected disposal")


def verify_claims(book, rights, prices, settings, costs):
    from quant.engine.rights import Claim

    previous = {}
    ownership = {}
    days = [d.date for d in book.daily]
    for d in book.daily:
        ownership[d.date] = previous
        previous = d.positions
    expected = []
    sales = []
    for offer in rights.offers:
        held = ownership.get(offer.ex_date, {}).get(offer.parent, 0)
        if not held:
            continue
        if not offer.denominator:
            raise ValueError("Unreviewed held rights")
        qty = held * offer.numerator // offer.denominator
        for date in days[days.index(offer.ex_date) :]:
            intrinsic = value = flow = ZERO
            if date == offer.sale_date:
                status = "sold"
                price = OpenPriceSlippage(settings.spread_bps, settings.impact_bps)(
                    offer.opening, "sell", qty, offer.volume
                )
                flow = (
                    qty * price - costs.charges(date.date(), "sell", qty * price).total
                )
                sales.append((date, offer.symbol, qty, price, flow))
            else:
                intrinsic = (
                    max(ZERO, prices[date][offer.parent] - offer.issue_price) * qty
                )
                if not qty:
                    status = "fraction"
                elif not offer.symbol:
                    status = "lapse"
                elif date == offer.quote_date:
                    status, value = "quoted", qty * offer.close
                else:
                    status, value = "pending", intrinsic
            expected.append(
                Claim(
                    date,
                    offer.parent,
                    held,
                    offer.issue_price,
                    qty,
                    offer.symbol,
                    status,
                    intrinsic,
                    value,
                    flow,
                )
            )
            if status in ("fraction", "lapse", "sold"):
                break
    actual = [
        (e.date, e.symbol, e.qty, e.price, e.net_cash_flow)
        for e in book.ledger
        if e.side == "rights_sale"
    ]
    if sorted(expected, key=lambda c: c.date) != book.rights or sorted(sales) != sorted(
        actual
    ):
        raise ValueError("Rights reconciliation failed")
