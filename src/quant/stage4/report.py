"""One offline report published jointly for the two roles."""

import pandas as pd

from quant.metrics.report import CSS, chart, fmt, table


def pct(x):
    return fmt(x, ".2%")


def render(stage, summary):
    rehearsal = summary["window"]["dry_run"]
    heading = (
        "Development rehearsal · Holdout sealed" if rehearsal else "Stage 4 evaluation"
    )
    label = "Illustrative rule result" if rehearsal else "Family verdict"
    outcome = summary["illustrative_rule_result" if rehearsal else "family_verdict"]
    caveat = (
        "Reused development dates. No holdout look was consumed. This result cannot authorize promotion."
        if rehearsal
        else "A pass permits Stage 5 review only."
    )
    rows = []
    gaps = []
    details = []
    lines = {}
    colors = {"EXP-012": "#007769", "EXP-011": "#7951a3", "TRI": "#45617e"}
    for role, s in summary["roles"].items():
        name = s["experiment"]
        frame = pd.read_csv(
            stage / role / "paths.csv", index_col="date", parse_dates=True
        )
        lines[name] = frame.net
        lines["TRI"] = frame.tri
        net = s["net"]
        rows.append(
            [
                name,
                *[
                    pct(s[k]["total_return"])
                    for k in ("gross", "net", "stress", "mix", "tri")
                ],
                fmt(net["sharpe"], ".3f"),
                fmt(s["gap"], "+.3f"),
            ]
        )
        b = s["bootstrap"]
        gaps.append(
            [
                name,
                fmt(b["gap_ci"][0], ".3f") + " to " + fmt(b["gap_ci"][1], ".3f"),
                fmt(b["p"], ".3f"),
            ]
        )
        risk = [
            [
                k,
                pct(v["cagr"]),
                pct(v["volatility"]),
                fmt(v["sharpe"], ".3f"),
                pct(v["max_drawdown"]),
                v["underwater"],
            ]
            for k, v in s.items()
            if k in ("net", "tri", "gross", "mix", "stress")
        ]
        annual = [
            [
                year,
                *[
                    pct(d[k])
                    for k in ("gross", "net", "stress", "tri", "mix", "mix_weight")
                ],
            ]
            for year, d in s["annual"].items()
        ]
        groups = [
            [
                k.replace("_", " "),
                v["sessions"],
                pct(v["net"]),
                pct(v["tri"]),
                fmt(v["net_sharpe"]),
                fmt(v["tri_sharpe"]),
            ]
            for k, v in s["regimes"].items()
        ]
        fills = [
            [
                k,
                v["equity_fills"],
                sum(v["rejected"].values()),
                fmt(v["fees"], "inr"),
                fmt(v["slippage"], "inr"),
                fmt(v["max_equity_participation"], ".4%"),
                v["rights_sales"],
                fmt(v["rights_proceeds"], "inr"),
            ]
            for k, v in s["execution"].items()
        ]
        e = s["execution"]["net"]
        details.append(f"""<section><h2>{name} · {"Primary" if role == "primary" else "Comparison only"}</h2>
        {table(["Book", "CAGR", "Volatility", "Sharpe", "Max drawdown", "Longest underwater"], risk)}
        <p>Net trough {s["trough"]} · Recovery {s["recovery"] or "pending at cutoff"} · Annual turnover {s["annual_turnover"]:.2f}× · Peak single-name weight {pct(e["peak_single_name_weight"])}</p>
        <h3>Calendar returns</h3>{table(["Year", "Gross", "Net", "2×", "TRI", "Mix", "Mix weight"], annual)}
        <h3>Prior-close index drawdown</h3>{table(["Regime", "Days", "Net", "TRI", "Net Sharpe", "TRI Sharpe"], groups)}
        <h3>Trading and corporate actions</h3>{table(["Book", "Fills", "Rejected", "Fees", "Slippage", "Max ADV", "RE sales", "RE proceeds"], fills)}
        <p>Average settled cash {pct(e["mean_settled_cash_weight"])} · Final cash {fmt(e["final_cash"], "inr")} · Unsettled {fmt(e["final_unsettled"], "inr")} · Lapsed rights tranches {e["rights_lapses"]} · Closed FIFO profit excluding best lot {fmt(e["closed_ex_best"], "inr")}</p>
        <p><a href="{role}/returns.csv">Daily returns</a> · <a href="{role}/net/ledger.csv">Net ledger</a> · <a href="{role}/net/rights.csv">Rights</a> · <a href="{role}/net/orders_rejected.csv">Rejections</a></p></section>""")
    delta = summary["primary_minus_comparison"]
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{heading}</title>
    <style>{CSS}</style><main><header><small>STAGE 4 / {summary["window"]["first"]}–{summary["window"]["last"]}</small>
    <h1>{heading}</h1><p>{caveat}</p></header>
    <section><h2>{label} · {outcome.replace("_", " ").upper()}</h2>
    <p>EXP-012 alone determines the result. All returns are cumulative before tax. The gap compares annualized net Sharpe to NIFTY 50 TRI.</p>
    {table(["Role", "Gross", "Net", "2×", "Mix", "TRI", "Sharpe", "Gap"], rows)}
    <p>Primary minus comparison · {100 * delta["total_return"]:+.2f} percentage points of return · {delta["sharpe"]:+.3f} Sharpe · {100 * delta["max_drawdown"]:+.2f} points of signed drawdown</p>
    <p><b style="color:#007769">● EXP-012</b> · <b style="color:#7951a3">● EXP-011</b> · <b style="color:#45617e">● TRI</b> · Growth of ₹1</p>{chart(pd.DataFrame(lines), colors, ".2f", 270)}
    <h3>Paired bootstrap</h3>{table(["Role", "95% Sharpe gap interval", "One-sided p"], gaps)}
    <p>10,000 circular draws of ten sessions. Comparison statistics are descriptive. The registered rule tests positive net return and consistency with development estimates. A pass does not establish superior Sharpe.</p></section>
    {"".join(details)}
    <section><h2>Scope and limits</h2><p>The mix sets its target each January from the preceding two years’ mean scored exposure and rebalances daily without costs. Regimes group days following drawdowns below 5%, from 5% through 10%, and above 10%. Orders use simulated opening fills and proxy fees. Unquoted reviewed rights lapse. Corporate-action price effects can still affect rankings.</p>
    <a href="summary.json">Full statistics</a> · <a href="completed.json">Artifact checksums</a></section></main></html>"""
    (stage / "report.html").write_text(html, encoding="utf8")
