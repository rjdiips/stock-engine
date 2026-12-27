from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from builders import make_bars
from quant.data.adjustments import add_returns, to_total_return, total_return_factor


def test_total_return_factor_is_adj_close_over_close():
    bars = make_bars("AAA")
    bars["adj_close"] = bars["close"] * 0.9
    factor = total_return_factor(bars)
    assert np.allclose(factor, 0.9)
    assert isinstance(factor, pd.Series)
    assert len(factor) == len(bars)


def test_to_total_return_scales_ohlc_but_not_volume():
    bars = make_bars("AAA", start=100.0)
    bars["adj_close"] = bars["close"] * 0.8
    out = to_total_return(bars)
    factor = 0.8
    for col in ("open", "high", "low", "close"):
        assert np.allclose(out[col], bars[col] * factor)
    assert np.allclose(out["close"], bars["adj_close"])
    assert np.allclose(out["volume"], bars["volume"])
    # Original frame is not mutated.
    assert bars["close"].iloc[0] == pytest.approx(100.0)


def test_to_total_return_with_factor_one_is_identity():
    bars = make_bars("AAA")
    out = to_total_return(bars)
    pd.testing.assert_frame_equal(out, bars)


def test_add_returns_computes_simple_returns():
    bars = make_bars("AAA", start=100.0).iloc[:3].copy()
    bars["adj_close"] = [100.0, 110.0, 99.0]
    out = add_returns(bars)
    assert np.isnan(out["return"].iloc[0])
    assert out["return"].iloc[1] == pytest.approx(0.10)
    assert out["return"].iloc[2] == pytest.approx(-0.10)
