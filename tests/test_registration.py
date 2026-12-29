import math

import pytest

from quant.engine.experiment import experiment
from quant.registration import classify_primary, verify


def test_frozen_roles_and_integrity():
    record = verify()
    assert record["roles"] == {"primary": "EXP-012", "comparison_only": "EXP-011"}
    assert record["looks_used"] == 0
    assert record["status"] == "sealed"


def test_bad_registration_does_not_load_files(tmp_path):
    path = tmp_path / "modified.json"
    path.write_text('{"roles":{"primary":"EXP-011"}}')
    with pytest.raises(ValueError, match="digest"):
        verify(path)


def test_decision_boundaries_are_unrounded_and_primary_only():
    limits = verify()["stage4"]
    sr = limits["min_net_sharpe"]
    gap = limits["min_sharpe_gap"]
    assert classify_primary(0.01, sr, gap) == "pass"
    assert classify_primary(0, 1, 1) == "reject_family"
    assert classify_primary(-0.1, 1, 1) == "reject_family"
    assert classify_primary(0.01, math.nextafter(sr, -math.inf), 1) == "reject_family"
    assert classify_primary(0.01, 1, math.nextafter(gap, -math.inf)) == "reject_family"
    assert classify_primary(0.01, None, 1) == "invalid"
    assert classify_primary(0.01, 1, math.nan) == "invalid"


@pytest.mark.parametrize(
    "strategy",
    [
        "retain_positions",
        "inverse_volatility",
        "low_volatility",
        "vol_target",
        "breadth",
    ],
)
def test_seal_blocks_before_market_access(tmp_path, strategy):
    cfg = tmp_path / "synthetic.toml"
    cfg.write_text(
        f'start=2015-01-01\nend=2022-01-01\nstrategy="{strategy}"\nuniverse="fake"\n'
    )
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="sealed"):
        experiment(cfg, tmp_path / "absent", out)
    assert not out.exists()
