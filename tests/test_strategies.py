import pandas as pd
import pytest

from quant.strategies import Signal


class Context:
    universe = ("AAA", "BBB", "CCC", "DDD")

    def is_rebalance_bar(self):
        return True

    def closes(self, n):
        frame = pd.DataFrame(100.0, index=range(253), columns=self.universe)
        frame.iloc[-22] = [110, 130, 100, 120]
        frame.iloc[-1] = [50, 99, 140, 90]
        return frame.tail(n)


def test_lookbacks_and_direction():
    ctx = Context()
    assert Signal("trend").on_bar(ctx) == {"CCC": 1 / 30}
    assert set(Signal("momentum").on_bar(ctx)) == {"AAA", "BBB", "DDD"}
    assert set(Signal("reversal").on_bar(ctx)) == {"AAA", "BBB", "DDD"}
    ctx.is_rebalance_bar = lambda: False
    assert Signal("trend").on_bar(ctx) is None


def test_exclude_short_history_and_deterministic_ties():
    ctx = Context()
    panel = ctx.closes(253)
    panel.iloc[-22] = 100.0
    panel.loc[0, "AAA"] = float("nan")
    ctx.closes = lambda n: panel.tail(n)
    assert list(Signal("momentum").on_bar(ctx)) == ["BBB", "CCC", "DDD"]
    panel.loc[0, "AAA"] = 100.0
    assert list(Signal("momentum").on_bar(ctx)) == ["AAA", "BBB", "CCC"]


def test_momentum_extension_changes_only_dates_and_snapshot():
    import tomllib

    from quant.config import REPO_ROOT

    root = REPO_ROOT / "configs" / "experiments"
    baseline = tomllib.loads((root / "exp-002.toml").read_text())
    for tag in ("extended", "forward"):
        config = tomllib.loads((root / f"exp-002-{tag}.toml").read_text())
        assert config["end"].isoformat() == "2021-12-31"
        assert config["start"].year == (2015 if tag == "extended" else 2018)
        for key in ("start", "end", "universe"):
            config[key] = baseline[key]
        assert config == baseline


def test_expanded_configs_match_development_protocol():
    import tomllib

    from quant.config import REPO_ROOT

    root = REPO_ROOT / "configs" / "experiments"
    base = tomllib.loads((root / "exp-002-extended.toml").read_text())
    assert str(base["start"]) == "2015-01-01"
    assert str(base["end"]) == "2021-12-31"
    assert base["universe"] == "pit_2015_2021"
    for i, name in enumerate(
        (
            "low_volatility",
            "near_high",
            "low_correlation",
            "inverse_volatility",
            "vol_target",
            "breadth",
        ),
        4,
    ):
        cfg = tomllib.loads((root / f"exp-{i:03}.toml").read_text())
        assert cfg["settings"].pop("floor_bonus") is True
        assert cfg == dict(base, strategy=name)


def test_defensive_signals_and_high_proximity():
    ctx = Context()
    frame = pd.DataFrame(
        {
            "A": [100.0, 110.0] * 126,
            "B": [100.0, 101.0] * 126,
            "C": [101.0, 100.0] * 126,
            "D": 100.0,
        }
    )
    frame["missing"] = float("nan")
    ctx.closes = lambda n: frame.tail(n)
    assert list(Signal("low_volatility").on_bar(ctx)) == ["D", "B", "C", "A"]
    assert Signal("near_high").on_bar(ctx) == {"A": 0.1, "B": 0.1, "D": 0.1, "C": 0.1}
    assert list(Signal("near_high").on_bar(ctx)) == ["A", "B", "D", "C"]
    assert list(Signal("low_correlation").on_bar(ctx)) == ["C", "A", "B"]
    ctx.closes = lambda n: frame[["A", "D"]].tail(n)
    assert Signal("low_correlation").on_bar(ctx) == {}


def test_second_round_windows_and_slots():
    ctx = Context()
    frame = pd.DataFrame({str(i): [100.0, 101.0] * 126 for i in reversed(range(12))})
    for name, window in [
        ("near_high", 252),
        ("low_volatility", 127),
        ("low_correlation", 127),
        ("inverse_volatility", 127),
        ("vol_target", 127),
        ("breadth", 127),
    ]:
        signal = Signal(name)

        def closes(n, window=window):
            assert n == window
            return frame.tail(n)

        ctx.closes = closes
        assert list(signal.on_bar(ctx)) == sorted(frame.columns)[:10]
        ctx.closes = lambda n: frame.tail(n - 1)
        assert signal.on_bar(ctx) == {}
    ctx.is_rebalance_bar = lambda: False
    assert signal.on_bar(ctx) is None


def test_inverse_volatility_caps_without_redistributing():
    ctx = Context()
    panel = pd.DataFrame(
        {"quiet": [100.0, 101.0] * 64, "loud": [100.0, 110.0] * 64, "flat": 100.0}
    )
    ctx.closes = lambda n: panel.tail(n)
    weights = Signal("inverse_volatility").on_bar(ctx)
    vol = panel.tail(127).pct_change().std()
    assert weights == pytest.approx(
        {"quiet": 0.15, "loud": 0.2 * vol.quiet / (vol.quiet + vol.loud)}
    )


def test_target_uses_recent_basket_risk_and_never_leverages():
    ctx = Context()
    panel = pd.DataFrame(
        {str(i): [100.0, 150.0] * 32 + [100.0, 102.0] * 32 for i in range(10)}
    )
    ctx.closes = lambda n: panel.tail(n)
    signal = Signal("vol_target")
    risk = panel["0"].pct_change().tail(63).std() * 252**0.5
    assert sum(signal.on_bar(ctx).values()) == pytest.approx(0.12 / risk)
    panel.iloc[-64:] = 100.0
    assert sum(signal.on_bar(ctx).values()) == pytest.approx(1.0)


def test_breadth_uses_all_qualified_members_and_includes_half():
    ctx = Context()
    panel = pd.DataFrame(100.0, index=range(127), columns=list("ABCDEFGHIJKL"))
    panel.iloc[:27] = 500.0
    panel.iloc[-1, 6:] = 101.0
    panel["short"] = float("nan")
    ctx.closes = lambda n: panel.tail(n)
    signal = Signal("breadth")
    assert signal.on_bar(ctx) == Signal("low_volatility").on_bar(ctx)
    assert len(signal.on_bar(ctx)) == 10
    panel.loc[126, "L"] = 100.0
    assert signal.on_bar(ctx) == {}
    ctx.is_rebalance_bar = lambda: False
    assert signal.on_bar(ctx) is None


def test_inverse_weights_fit_broker_decimal_budget():
    from decimal import Decimal

    ctx = Context()
    for offset in range(10, 30):
        panel = pd.DataFrame(
            {str(i): [100.0, 100.0 + offset + i] * 64 for i in range(10)}
        )
        ctx.closes = lambda n, panel=panel: panel.tail(n)
        weights = Signal("inverse_volatility").on_bar(ctx)
        assert sum(Decimal(str(w)) for w in weights.values()) <= 1


def test_retention_buffer_and_ineligible_exits():
    ctx = Context()
    panel = pd.DataFrame(
        {f"S{i:02}": [100.0, 101.0] * 64 for i in reversed(range(1, 17))}
    )
    panel["S00"] = 100.0
    panel["short"] = float("nan")
    ctx.closes = lambda n: panel.tail(n)
    ctx.held = frozenset({"S00", "S15", "S16", "gone", "short"})
    targets = Signal("retain_positions").on_bar(ctx)
    assert set(targets) == {f"S{i:02}" for i in range(1, 10)} | {"S15"}
    assert sum(targets.values()) == pytest.approx(1)
    ctx.held = frozenset()
    assert Signal("retain_positions").on_bar(ctx) == Signal(
        "inverse_volatility"
    ).on_bar(ctx)


def test_turnover_experiments_change_only_band_and_retention():
    import tomllib

    from quant.config import REPO_ROOT

    root = REPO_ROOT / "configs" / "experiments"
    control = tomllib.loads((root / "exp-007.toml").read_text())
    for i in (10, 11, 12):
        cfg = tomllib.loads((root / f"exp-{i:03}.toml").read_text())
        assert cfg["settings"].pop("rebalance_band", 0) == (0 if i == 11 else 0.02)
        assert cfg == dict(
            control, strategy="inverse_volatility" if i == 10 else "retain_positions"
        )
