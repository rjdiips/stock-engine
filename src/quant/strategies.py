"""Pre-registered M4 screens. No portfolio or order state."""

from dataclasses import dataclass

from quant.engine import BarContext

WINDOWS = {
    "trend": 200,
    "momentum": 253,
    "reversal": 6,
    "low_volatility": 127,
    "near_high": 252,
    "low_correlation": 127,
    "inverse_volatility": 127,
    "retain_positions": 127,
    "vol_target": 127,
    "breadth": 127,
}


def _defensive_weights(name, panel, returns, held, *, slots=10, rank=15, cap=0.15):
    if name == "breadth":
        above = panel.iloc[-1] > panel.tail(100).mean()
        if above.sum() * 2 < len(above):
            return {}

    vol = returns.std()
    inverse_weighted = name in {"inverse_volatility", "retain_positions"}
    if inverse_weighted:
        vol = vol[vol > 0]
    if name == "retain_positions":
        ranked = vol.sort_values(kind="stable")
        keep = [s for s in ranked.index[:rank] if s in held]
        remaining = [s for s in ranked.index if s not in keep]
        selected = ranked.loc[(keep + remaining)[:slots]]
    else:
        selected = vol.nsmallest(slots)
    if selected.empty:
        return {}
    if inverse_weighted:
        inverse = 1 / selected
        weights = inverse / inverse.sum() * (len(selected) / slots)
        # Round down to keep the broker's exact decimal sum within budget.
        return {s: int(min(w, cap) * 10**12) / 10**12 for s, w in weights.items()}

    scale = 1.0
    if name == "vol_target":
        # Unfilled slots earn zero. Estimate covariance through basket returns.
        basket = returns[selected.index].tail(63).sum(axis=1) / 10
        risk = basket.std() * 252**0.5
        if risk > 0.12:
            scale = 0.12 / risk
    return {symbol: scale / 10 for symbol in selected.index}


@dataclass(frozen=True)
class Signal:
    name: str

    def __post_init__(self):
        if self.name not in WINDOWS:
            raise ValueError(f"Unknown strategy: {self.name}")

    def on_bar(self, ctx: BarContext):
        if not ctx.is_rebalance_bar():
            return None
        n = WINDOWS[self.name]
        panel = ctx.closes(n).dropna(axis=1).sort_index(axis=1)
        if len(panel) < n:
            return {}
        if self.name == "trend":
            above = panel.iloc[-1] > panel.mean()
            return {s: 1 / 30 for s in above.index[above]}
        slots = 10
        if self.name in {"reversal", "momentum"}:
            slots = 3
            end = -1 if self.name == "reversal" else -22
            score = panel.iloc[end] / panel.iloc[0] - 1
        elif self.name == "near_high":
            score = panel.iloc[-1] / panel.max()
        else:
            returns = panel.pct_change(fill_method=None).iloc[1:]
            if self.name != "low_correlation":
                held = ctx.held if self.name == "retain_positions" else frozenset()
                return _defensive_weights(self.name, panel, returns, held)
            correlations = returns.corr()
            for symbol in correlations:
                correlations.at[symbol, symbol] = float("nan")
            # Suppress floating-point noise in mathematically tied correlations.
            score = correlations.mean().round(12)
        ascending = self.name not in {"momentum", "near_high"}
        leaders = score.dropna().sort_values(ascending=ascending, kind="stable")
        return {s: 1 / slots for s in leaders.index[:slots]}
