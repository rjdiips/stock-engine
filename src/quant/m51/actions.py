"""Independent notice coverage check against the frozen exchange parser."""

import re
from decimal import Decimal
from fractions import Fraction

import pandas as pd

from quant.data.pit import actions_for

# Reviewed development notices outside the execution ticker's lifespan.
# Neither ticker has an execution mark on the notice date.
OUTSIDE = {
    ("INE180K01011", "BHARATFIN", "2015-09-14", "annual general meeting"),
    (
        "INE121J01017",
        "INDUSTOWER",
        "2021-02-08",
        "interim dividend - rs 17.82 per share",
    ),
}
DIVIDEND = re.compile(r"\bdiv(?:i?dend)?\b")
ADMIN = re.compile(
    r"(?:ann+ual general meeting(?:\s*/\s*change in registrar and transfer agent)?|buy[ -]?back(?: of shares)?)"
)


def payout(subject):
    """Parse every cash component, including a terminal amount without 'per share'."""
    text = subject.partition("including")[0]
    parts = DIVIDEND.split(text)[1:]
    total = Decimal(0)
    for part in parts:
        match = re.match(r"[\s.:/-]*(?:(?:rs|re)[\s.:/-]*)*(\d+(?:\.\d+)?)", part)
        if not match or "%" in part:
            raise ValueError(f"Review dividend {subject}")
        tail = part[match.end() :].split("bonus")[0]
        if re.search(r"\d", tail):
            raise ValueError(f"Ambiguous dividend {subject}")
        total += Decimal(match[1])
    return total


def checked_actions(bars, records):
    lookup = bars[["date", "symbol", "isin"]].copy()
    lookup["issuer"] = lookup["isin"].str[:7]
    if lookup.duplicated(["issuer", "date"]).any():
        raise ValueError("Ambiguous issuer/date mapping")
    issuer_set = set(lookup.issuer)
    symbols = set(lookup.symbol)
    names = lookup.set_index(["issuer", "date"]).symbol.to_dict()
    notices = records.copy()
    notices["date"] = pd.to_datetime(notices.exDate, format="%d-%b-%Y")
    notices["issuer"] = notices["isin"].str[:7]
    relevant = notices[notices.issuer.isin(issuer_set) | notices.symbol.isin(symbols)]
    actions, exceptions = actions_for(bars, records)
    parsed = {(e.symbol, e.ex_date, e.type): e.value for e in actions.itertuples()}
    flagged = {(e.symbol, e.date, e.subject) for e in exceptions.itertuples()}
    seen = set()
    dispositions = []
    for row in relevant.itertuples():
        subject = row.subject.strip().lower()
        symbol = names.get((row.issuer, row.date))
        key = (row.isin, row.symbol, str(row.date.date()), subject)
        if symbol is None:
            if key not in OUTSIDE:
                raise ValueError(f"Unmapped action {key}")
            treatment = "outside execution history"
        elif ADMIN.fullmatch(subject):
            treatment = "meeting or voluntary buyback"
        elif (symbol, row.date, subject) in flagged:
            treatment = "held-event control"
        else:
            factor = Fraction(1)
            if bonus := re.search(r"bonus[\s:-]*(\d+)\s*:\s*(\d+)", subject):
                factor += Fraction(int(bonus[1]), int(bonus[2]))
            if change := re.search(
                r"fr(?:o)?m\s+r[es]\.?\s*([\d.]+).*?to\s+r[es]\.?\s*([\d.]+)", subject
            ):
                factor *= Fraction(change[1]) / Fraction(change[2])
            cash = payout(subject)
            expected = {}
            if factor != 1:
                expected["split"] = float(factor)
            if cash:
                expected["dividend"] = float(Fraction(cash) / factor)
            if not expected or re.search(
                r"capital reduction|spin[ -]?off|right[s]?\b|consolidation|return of capital",
                subject,
            ):
                raise ValueError(f"Unclassified action {key}")
            for kind, value in expected.items():
                event = (symbol, row.date, kind)
                if event in seen or abs(parsed.get(event, 0) - value) > 1e-10:
                    raise ValueError(f"Duplicate or inconsistent {kind} {key}")
                seen.add(event)
            treatment = "+".join(expected)
        dispositions.append([*key, symbol, treatment])
    if seen != set(parsed):
        raise ValueError("Unreconciled parsed events")
    return (
        actions,
        exceptions,
        {
            "excluded_other_issuers": len(records) - len(relevant),
            "review": dispositions,
        },
    )
