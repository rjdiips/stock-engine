"""Calendar-time growth, daily risk statistics and moving-block inference."""

import math
from statistics import NormalDist

import numpy as np

YEAR = 252


def divide(x, y):
    return (
        float(x / y)
        if math.isfinite(y) and abs(y) > 1e-14 and math.isfinite(x)
        else None
    )


def hurdle(rf):
    return (1 + rf) ** (1 / YEAR) - 1


def performance(nav, rf):
    if nav.empty or not np.isfinite(nav).all() or (nav <= 0).any():
        raise ValueError("Expected finite positive NAV")
    r = nav.pct_change().iloc[1:]
    excess = r - hurdle(rf)
    draw = nav / nav.cummax() - 1
    total = float(nav.iloc[-1] / nav.iloc[0] - 1)
    days = (nav.index[-1] - nav.index[0]).days
    growth = (1 + total) ** (365.25 / days) - 1 if days else None
    vol = float(r.std() * math.sqrt(YEAR)) if len(r) > 1 else None
    negative = draw < 0
    return {
        "total_return": total,
        "cagr": growth,
        "volatility": vol,
        "sharpe": divide(excess.mean() * math.sqrt(YEAR), r.std()),
        "sortino": divide(
            excess.mean() * math.sqrt(YEAR), np.sqrt((excess.clip(upper=0) ** 2).mean())
        ),
        "max_drawdown": float(draw.min()),
        "calmar": divide(growth or 0, -draw.min()),
        "underwater": int(negative.groupby((~negative).cumsum()).sum().max()),
    }


def relative(nav, bench, rf):
    if not nav.index.equals(bench.index):
        raise ValueError("Benchmark sessions differ")
    x = bench.pct_change().iloc[1:] - hurdle(rf)
    y = nav.pct_change().iloc[1:] - hurdle(rf)
    beta = divide(y.cov(x), x.var()) if len(x) > 1 else None
    return {
        "beta": beta,
        "alpha": float((y.mean() - beta * x.mean()) * YEAR)
        if beta is not None
        else None,
        "information_ratio": divide((y - x).mean() * math.sqrt(YEAR), (y - x).std()),
    }


def confidence(nav, rf):
    """Circular block bootstrap. Cap working memory by drawing batches."""
    r = nav.pct_change().iloc[1:].to_numpy()
    n = len(r)
    if n < 20:
        return {}
    rng = np.random.default_rng(42)
    sharpes = []
    growth = []
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    for _ in range(10):
        starts = rng.integers(n, size=(100, (n + 9) // 10, 1))
        sample = r[(starts + np.arange(10)) % n].reshape(100, -1)[:, :n]
        sd = sample.std(axis=1, ddof=1)
        valid = sd > 1e-14
        sharpes.extend(
            (sample[valid].mean(axis=1) - hurdle(rf)) * math.sqrt(YEAR) / sd[valid]
        )
        growth.extend(np.expm1(np.log1p(sample).sum(axis=1) / years))
    return {
        k: np.quantile(vals, [0.025, 0.975]).tolist()
        for k, vals in (("sharpe", sharpes), ("cagr", growth))
        if vals
    }


def deflated_sharpe(nav, rf, trials):
    """Trials are the actual annualised Sharpes from the search, including this one."""
    if len(trials) < 2 or len(nav) < 6:
        return None
    normal = NormalDist()
    n = len(trials)
    threshold = (
        np.std(trials, ddof=1)
        / math.sqrt(YEAR)
        * (
            0.422784 * normal.inv_cdf(1 - 1 / n)
            + 0.577216 * normal.inv_cdf(1 - 1 / (math.e * n))
        )
    )
    r = nav.pct_change().iloc[1:] - hurdle(rf)
    sr = divide(r.mean(), r.std())
    if sr is None:
        return None
    variance = 1 - r.skew() * sr + (r.kurt() + 2) * sr**2 / 4
    return (
        normal.cdf((sr - threshold) * math.sqrt((len(r) - 1) / variance))
        if variance > 0
        else None
    )


def monthly(nav):
    closes = nav.groupby(nav.index.to_period("M")).last()
    return {
        str(k): float(v)
        for k, v in (closes / closes.shift(fill_value=nav.iloc[0]) - 1).items()
    }
