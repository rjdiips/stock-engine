"""Paired inference on aligned daily strategy and benchmark returns."""

import numpy as np

from .performance import YEAR


def holm(pvalues):
    """Step-down family-wise error adjustment, in original candidate order."""
    p = np.asarray(pvalues, dtype=float)
    if not np.isfinite(p).all() or (p < 0).any() or (p > 1).any():
        raise ValueError("Invalid probability")
    idx = p.argsort()
    corrected = np.empty_like(p)
    corrected[idx] = np.minimum(
        1, np.maximum.accumulate(p[idx] * np.arange(len(p), 0, -1))
    )
    return corrected.tolist()


def paired_blocks(net, benchmark, years, *, draws=10000, block=10, seed=42):
    """Percentile intervals and centered one-sided null of zero Sharpe gap."""
    x, y = np.asarray(net, dtype=float), np.asarray(benchmark, dtype=float)
    n = len(x)
    if (
        x.ndim != 1
        or x.shape != y.shape
        or not 1 <= block < n
        or years <= 0
        or draws < 1
        or not np.isfinite([x, y]).all()
        or (x <= -1).any()
        or (y <= -1).any()
    ):
        raise ValueError("Expected aligned finite returns and positive horizon")

    def sharpe(a):
        sd = a.std(axis=-1, ddof=1)
        if np.any(sd <= 1e-14):
            raise ValueError("Undefined Sharpe for constant returns")
        return a.mean(axis=-1) * np.sqrt(YEAR) / sd

    observed = sharpe(x) - sharpe(y)
    rng = np.random.default_rng(seed)
    samples = []
    for start in range(0, draws, 128):
        size = min(128, draws - start)
        offsets = rng.integers(n, size=(size, (n + block - 1) // block, 1))
        idx = ((offsets + np.arange(block)) % n).reshape(size, -1)[:, :n]
        # Identical blocks preserve both serial and cross-series dependence.
        sr = sharpe(x[idx])
        growth = np.expm1(np.log1p(x[idx]).sum(axis=1) / years)
        samples.append(np.column_stack([sr, growth, sr - sharpe(y[idx])]))
    sample = np.concatenate(samples)
    lo, hi = np.quantile(sample, [0.025, 0.975], axis=0)
    result = {
        k: [float(a), float(b)]
        for k, a, b in zip(("sharpe_ci", "cagr_ci", "gap_ci"), lo, hi)
    }
    result["p"] = float(
        (1 + np.count_nonzero(sample[:, 2] - observed >= observed)) / (draws + 1)
    )
    return result
