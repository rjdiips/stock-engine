"""Require identical labelled sessions before sampling paired blocks."""

import pandas as pd

from quant.metrics.significance import paired_blocks as original_blocks


def paired_blocks(net, benchmark, *args, **kwargs):
    if (isinstance(net, pd.Series) or isinstance(benchmark, pd.Series)) and not (
        isinstance(net, pd.Series)
        and isinstance(benchmark, pd.Series)
        and net.index.equals(benchmark.index)
        and net.index.is_unique
        and net.index.is_monotonic_increasing
    ):
        raise ValueError("Misaligned bootstrap samples")
    return original_blocks(net, benchmark, *args, **kwargs)
