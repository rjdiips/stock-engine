import numpy as np
import pandas as pd
import pytest

from quant.metrics.significance import holm, paired_blocks
from quant.walkforward import decision, folds, validate_protocol


def test_training_exposure_is_past_only_and_boundary_return_is_scored_once():
    dates = pd.bdate_range("2016-01-01", "2021-12-31")
    frame = pd.DataFrame(
        100.0, index=dates, columns=["net", "benchmark", "gross", "stress"]
    )
    frame["exposure"] = 0.25
    frame.loc["2017":, "exposure"] = 0.75
    frame.loc["2017":, "benchmark"] = 120.0
    frame.loc["2017":, "net"] = 110.0
    parts = list(folds(frame))
    first = parts[0]
    assert first.mix.iloc[0] == pytest.approx(0.05)
    assert first.net.iloc[0] == pytest.approx(0.1)
    assert first.weight.iloc[0] == 0.25
    stitched = pd.concat(parts)
    assert stitched.index.equals(dates[dates.year >= 2017])
    assert (1 + stitched.net).prod() == pytest.approx(1.1)
    assert parts[2].weight.iloc[0] == 0.75
    frame.loc[pd.Timestamp("2022-01-03")] = 0
    with pytest.raises(ValueError):
        list(folds(frame))


def test_lock_and_stage_three():
    validate_protocol()
    assert decision(0.9, 0.8, 3)
    assert not decision(0.9, 0.8, 2)
    assert not decision(0.8, 0.8, 4)
    assert not decision(None, 0.8, 5)


def test_paired_blocks_deterministic_and_identical_series():
    r = np.random.default_rng(3).normal(0.001, 0.02, 200)
    result = paired_blocks(r, r, 1, draws=500)
    assert result == paired_blocks(r, r, 1, draws=500)
    assert result["gap_ci"] == [0.0, 0.0]
    assert result["p"] == 1
    assert holm([0.03, 0.01, 0.04]) == pytest.approx([0.06, 0.03, 0.06])
    with pytest.raises(ValueError):
        paired_blocks(r, r[:-1], 1)


def test_evaluation_reconciles_levels_and_excludes_training(monkeypatch):
    from quant import walkforward as wf

    monkeypatch.setitem(wf.POLICY, "draws", 200)
    dates = pd.bdate_range("2016-01-01", "2021-12-31")
    changes = np.random.default_rng(21).normal(0.0002, 0.01, len(dates))
    nav = pd.DataFrame(index=dates)
    nav["benchmark"] = (1 + changes).cumprod()
    nav["net"] = (1 + changes + 0.001).cumprod()
    nav["gross"] = nav["stress"] = nav.net
    nav["exposure"] = 0.5
    regimes = pd.Series("correction", index=dates)
    stats, annual, test, path = wf.evaluate(nav, [0.1, 0.3, 0.5], regimes)
    assert len(annual) == 5 and stats["wins"] == 5 and stats["pass"]
    assert test.index.min().year == 2017
    assert path.index[0] == nav.loc["2016"].index[-1]
    assert stats["net"]["total_return"] == pytest.approx(
        nav.net.iloc[-1] / nav.net.loc["2016"].iloc[-1] - 1
    )
    assert stats["gap_ci"][0] > 0
    assert stats["regimes"]["correction"]["sessions"] == len(test)


def test_m5_refuses_changed_inputs(tmp_path, monkeypatch):
    from quant import walkforward as wf

    monkeypatch.setattr(wf, "REPO_ROOT", tmp_path)
    (tmp_path / "changed").write_text("edited")
    monkeypatch.setattr(
        wf, "validate_protocol", lambda: {"inputs": {"changed": "original"}}
    )
    with pytest.raises(ValueError, match="Frozen input"):
        wf.load_inputs()
