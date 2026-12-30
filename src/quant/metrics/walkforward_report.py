"""Offline M5 comparison for the fixed development protocol."""

from .report import CSS, chart, fmt, table


def render(out, summary, rows, paths):
    def pct(x):
        return fmt(x, ".2%")

    def interval(pair, style=".2f"):
        return " to ".join(fmt(x, style) for x in pair)

    colors = {"010": "#007769", "011": "#6755ab", "012": "#b95a25", "TRI": "#46586b"}
    legend = " &nbsp; ".join(
        f'<span style="color:{v}">● {k}</span>' for k, v in colors.items()
    )
    stage = []
    uncertainty = []
    risk = []
    diagnostics = []
    for key, s in summary.items():
        stage.append(
            [
                key,
                "Pass" if s["pass"] else "Reject",
                f"{s['wins']}/5",
                fmt(s["net"]["sharpe"]),
                fmt(s["benchmark"]["sharpe"]),
                fmt(s["gap"], "+.3f"),
                pct(s["net"]["max_drawdown"]),
            ]
        )
        uncertainty.append(
            [
                key,
                interval(s["gap_ci"]),
                fmt(s["p"], ".3f"),
                fmt(s["holm"], ".3f"),
                pct(s["dsr"]),
                interval(s["sharpe_ci"]),
                interval(s["cagr_ci"], ".1%"),
            ]
        )
        risk.append(
            [
                key,
                *[
                    pct(s[k]["total_return"])
                    for k in ("gross", "net", "stress", "benchmark", "mix")
                ],
                pct(s["net"]["cagr"]),
                fmt(s["mix"]["sharpe"]),
            ]
        )
        for name, group in s["regimes"].items():
            diagnostics.append(
                [
                    key,
                    name.replace("_", " "),
                    group["sessions"],
                    fmt(group["net_sharpe"]),
                    fmt(group["tri_sharpe"]),
                ]
            )
    annual = [
        [
            r["experiment"],
            r["year"],
            pct(r["weight"]),
            *[pct(r[k]) for k in ("gross", "net", "stress", "benchmark", "mix")],
            fmt(r["net_sharpe"]),
            fmt(r["benchmark_sharpe"]),
            "Yes" if r["win"] else "No",
        ]
        for r in rows
    ]
    omit = [
        [
            key,
            *[
                fmt(x["net_sharpe"] - x["tri_sharpe"], "+.3f")
                for x in s["omit_year"].values()
            ],
        ]
        for key, s in summary.items()
    ]
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>M5 · Frozen walk-forward tests</title><style>{CSS}</style><main>
    <header><small>M5 / NSE EQUITIES / DEVELOPMENT ONLY</small><h1>Walk-forward results</h1>
    <p>2017–2021 · {len(paths) - 1:,} daily returns · 010 bands / 011 retention / 012 both</p></header>
    <section><h2>Stage 3 · Consistency across years</h2>
    {table(["EXP", "Decision", "Wins", "Net Sharpe", "TRI Sharpe", "Gap", "Drawdown"], stage)}
    <p>The net Sharpe must exceed NIFTY 50 TRI over the joined path and in at least three years. Decisions use unrounded values. All returns are pre-tax.</p>
    <p>{legend}</p>{chart(paths, colors, ".2f", 290)}
    <p>Growth of one rupee from the final 2016 close. Positions and unsettled cash carry across years. All 15 year-end replays matched the frozen M4 rights runs.</p>
    {table(["EXP", "Gross", "Net", "2× costs", "TRI", "Mix", "Net CAGR", "Mix Sharpe"], risk)}</section>
    <section><h2>Statistical evidence</h2>
    {table(["EXP", "95% Sharpe gap", "One-sided p", "Holm p", "DSR", "95% Sharpe", "95% CAGR"], uncertainty)}
    <p>10,000 paired circular resamples of ten sessions. The one-sided centered test measures Sharpe improvement over TRI. Holm adjusts for the three comparisons. Intervals are marginal.</p>
    <p>Deflated Sharpe (DSR) compares against an estimated selection hurdle using seven related trials. Their similar Sharpes produce a low hurdle. DSR does not measure index outperformance.</p>
    <p class="warning">M4 used these dates during strategy design. This retrospective check cannot establish performance on unseen data. The holdout remains sealed.</p></section>
    <section><h2>Calendar folds</h2><p>Each mix uses the previous two calendar years’ mean scored exposure to TRI, with remaining capital in zero-yield cash. Targets reset annually with costless daily rebalancing. The initial 252 sessions warm up the signal. There is no refitting.</p>
    {table(["EXP", "Year", "Mix weight", "Gross", "Net", "2×", "TRI", "Mix", "Sharpe", "TRI Sharpe", "Win"], annual)}</section>
    <section><h2>Does the Sharpe advantage depend on one year?</h2>
    <p>Each column omits the indicated year from the joined returns without changing any orders. Negative values favor TRI.</p>
    {table(["EXP", "2017", "2018", "2019", "2020", "2021"], omit)}
    <h2>Sharpe by prior-close index drawdown</h2><p>Near peak is below 5%, correction spans 5–10%, and bear exceeds 10%. Conditional ratios are descriptive.</p>
    {table(["EXP", "Regime", "Days", "Net Sharpe", "TRI Sharpe"], diagnostics)}
    <p><a href="manifest.json">Manifest</a> · <a href="folds.csv">Annual folds</a> · <a href="summary.json">Full results</a></p></section></main></html>"""
    (out / "report.html").write_text(html, encoding="utf8")
