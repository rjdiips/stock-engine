import pandas as pd
import pytest

from quant.robustness import Retention, regimes, scenarios


def test_grid_preserves_controls_and_separates_costs():
    for i, n in ((11, 10), (12, 12)):
        grid = scenarios(i)
        assert len(grid) == n + 14
        assert len({row.name for row in grid}) == len(grid)
        assert len([row for row in grid if row.group == "parameter"]) == n
        if i == 11:
            assert all(row.band == 0 for row in grid)
        else:
            assert grid[0].band == 0.02
        assert grid[0].signal == Retention()
        double = next(x for x in grid if x.name == "2x")
        assert (double.fees, double.spread, double.impact) == (2, 2, 2)


def test_retention_neighbours_resize_and_respect_rank():
    class Context:
        held = frozenset({"S14"})

        def is_rebalance_bar(self):
            return True

        def closes(self, n):
            assert n == 102
            return pd.DataFrame(
                {f"S{i:02}": [100.0, 101.0] * 51 for i in reversed(range(16))}
            )

    c = Context()
    s = Retention(lookback=101, slots=8, rank=15, cap=0.12)
    weights = s.on_bar(c)
    assert len(weights) == 8 and "S14" in weights
    assert sum(weights.values()) == pytest.approx(0.96)
    assert "S14" not in Retention(lookback=101, rank=12).on_bar(c)


def test_regimes_use_previous_close_and_strict_bear_threshold():
    levels = pd.Series([100, 95, 90, 89, 101, 101])
    assert list(regimes(levels).iloc[1:]) == [
        "near_peak",
        "correction",
        "correction",
        "bear",
        "near_peak",
    ]


def test_cost_scaling_does_not_mutate_settings():
    from quant.engine import Settings
    from quant.robustness import execution_settings

    frozen = Settings(rebalance_band=0.02, rebalance_every=21)
    grid = {c.name: c for c in scenarios(12)}
    spread = execution_settings(frozen, grid["spread_2x"])
    assert spread.spread_bps == 10 and spread.impact_bps == 20
    triple = execution_settings(frozen, grid["3x"])
    assert triple.spread_bps == 15 and triple.impact_bps == 60
    assert frozen.spread_bps == 5 and frozen.impact_bps == 20
    assert execution_settings(frozen, grid["baseline"]) == frozen


def test_scoring_excludes_warmup_and_counts_every_return_once():
    import numpy as np

    from quant.metrics.robustness import score

    days = pd.bdate_range("2016-01-01", "2021-12-31")
    rng = np.random.default_rng(23)
    levels = (1 + rng.normal(0.0005, 0.01, len(days))).cumprod()
    daily = pd.DataFrame(
        {
            "net": levels,
            "fees": 1.0,
            "slippage": 2.0,
            "turnover": 0.1,
            "exposure": 0.7,
            "fills": 1,
            "rejections": 0,
        },
        index=days,
    )
    reference = pd.DataFrame({"benchmark": levels}, index=days)
    stats, annual, groups, nav = score(daily, reference, regimes(reference.benchmark))
    assert len(annual) == 5
    assert sum(g["sessions"] for g in groups) == len(nav) - 1 == stats["fees"]
    assert stats["slippage"] == 2 * stats["fees"]
    assert stats["gap"] == pytest.approx(0)
    assert stats["wins"] == 0
    assert stats["return"] == pytest.approx(
        levels[-1] / daily.net.loc["2016"].iloc[-1] - 1
    )
