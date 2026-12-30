"""Offline HTML, rendered solely from the run's published data."""

import json
from html import escape

import numpy as np
import pandas as pd


def fmt(x, style=".2f"):
    if x is None or pd.isna(x):
        return "—"
    if style == "inr":
        return f"₹{x:,.2f}"
    return format(x, style)


def table(columns, rows):
    def row(tag, values):
        return (
            "<tr>"
            + "".join(f"<{tag}>{escape(str(v))}</{tag}>" for v in values)
            + "</tr>"
        )

    return (
        '<div class="scroll"><table>'
        + row("th", columns)
        + "".join(row("td", r) for r in rows)
        + "</table></div>"
    )


def chart(nav, series, style=".0%", height=190):
    values = nav[list(series)].to_numpy()
    if not np.isfinite(values).any():
        return "<p>Needs more observations or nonzero volatility.</p>"
    low, high = np.nanmin(values), np.nanmax(values)
    if high == low:
        high += 0.01
    width = 960

    def x(i):
        return 86 + 845 * i / max(1, len(nav) - 1)

    def y(v):
        return 14 + (high - v) / (high - low) * (height - 49)

    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(", ".join(series))}">'
    ]
    for v in np.linspace(low, high, 4):
        parts.append(
            f'<path stroke="#dde3e5" d="M86 {y(v)}H931"/><text x="76" y="{y(v) + 4}" text-anchor="end">{fmt(v, style)}</text>'
        )
    for i in np.linspace(0, len(nav) - 1, min(len(nav), 6), dtype=int):
        parts.append(
            f'<text x="{x(i)}" y="{height - 9}" text-anchor="middle">{nav.index[i]:%d %b %y}</text>'
        )
    for col, color in series.items():
        pen = "M"
        points = []
        for i, v in enumerate(nav[col]):
            if np.isfinite(v):
                points.append(f"{pen}{x(i):.1f},{y(v):.2f}")
                pen = "L"
            else:
                pen = "M"
        if points:
            parts.append(
                f'<path fill="none" stroke="{color}" stroke-width="2.2" d="{"".join(points)}"/>'
            )
    return "".join(parts) + "</svg>"


def heatmap(months):
    cells = []
    for year in sorted({m[:4] for m in months}):
        cells.append(f"<tr><td>{year}</td>")
        for n in range(1, 13):
            v = months.get(f"{year}-{n:02}")
            color = (
                "#f3f5f6"
                if v is None
                else ("#a6ded1" if v > 0 else "#ffcabb")
                if abs(v) > 0.04
                else ("#e0f4ef" if v >= 0 else "#ffebe5")
            )
            cells.append(f'<td style="background:{color}">{fmt(v, ".1%")}</td>')
        cells.append("</tr>")
    labels = "".join(
        f"<th>{m}</th>"
        for m in [
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ]
    )
    return (
        '<div class="scroll"><table><tr><th>Year</th>'
        + labels
        + "</tr>"
        + "".join(cells)
        + "</table></div>"
    )


CSS = """
*{box-sizing:border-box}body{margin:0;background:#f3f5f5;color:#173246;font:15px/1.55 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1100px;margin:auto;padding:32px 18px}header,section{padding:24px 30px;border-radius:14px;margin-bottom:16px;background:white;border:1px solid #dfe6e7;break-inside:avoid}
header{background:#113246;color:white;border:0}header small{color:#83e1cc;letter-spacing:2px;font-weight:bold}
h1,h2,h3,p{margin:0 0 12px}h1{font-size:30px;margin-top:8px}h2{font-size:20px}h3{font-size:15px;margin-top:20px}
p,footer{color:#506575;font-size:14px}header p{color:#c7d5dd}.cards,.pair{display:grid;grid-template-columns:repeat(4,1fr);gap:15px}.pair{grid-template-columns:1fr 1fr}.cards b{display:block;font-size:25px;font-weight:600}.cards span{color:#d2e3e8;font-size:13px}
table{border-collapse:collapse;width:100%;font-size:13px}td,th{text-align:right;white-space:nowrap;padding:8px 7px;border-bottom:1px solid #e1e8eb}th{color:#526b79;font-weight:500}td:first-child,th:first-child{text-align:left}tr:nth-child(2){font-weight:600}.scroll{overflow-x:auto}.pair>*{min-width:0}svg{display:block;width:100%;margin-top:8px}text{font:12px system-ui;fill:#506575}a{color:#0b7369}.legend{display:flex;flex-wrap:wrap;gap:16px;font-size:13px;font-weight:600}.warning{background:#fff3dc;padding:12px;border-radius:8px;color:#754408}
@media(max-width:750px){.pair{display:block}.cards{grid-template-columns:1fr 1fr}.cards b{font-size:19px}header,section{padding:16px}svg{min-width:620px}section{overflow:auto}}
@media print{body{background:white}main{padding:0}*{print-color-adjust:exact}section{break-inside:avoid}}
"""


def render(out):
    s = json.loads((out / "summary.json").read_text(encoding="utf8"))
    nav = pd.read_csv(out / "nav.csv", index_col="date", parse_dates=True)
    m = s["metrics"]
    net = m["net"]
    t = s["trades"]
    ref = s["reference"]

    def pct(x):
        return fmt(x, ".2%")

    def cash(x):
        return fmt(x, "inr")

    labels = {
        "net": "Net",
        "gross": "Gross",
        "stress": "2× costs",
        "post_tax": "Post-tax estimate",
        "benchmark": s["benchmark"],
        "blend": "Exposure blend",
    }
    cards = [
        ("Net return", pct(net["total_return"])),
        ("Final NAV", cash(s["final"])),
        ("Max drawdown", pct(net["max_drawdown"])),
        ("Sharpe", fmt(net["sharpe"])),
    ]
    hero = "".join(f"<div><span>{k}</span><b>{v}</b></div>" for k, v in cards)
    stats = table(
        [
            "Series",
            "Return",
            "CAGR",
            "Volatility",
            "Sharpe",
            "Sortino",
            "Calmar",
            "Max DD",
            "Underwater¹",
        ],
        [
            [
                labels[k],
                pct(v["total_return"]),
                pct(v["cagr"]),
                pct(v["volatility"]),
                fmt(v["sharpe"]),
                fmt(v["sortino"]),
                fmt(v["calmar"]),
                pct(v["max_drawdown"]),
                v["underwater"],
            ]
            for k, v in m.items()
        ],
    )
    rel = table(
        ["Reference", "Alpha / yr", "Beta", "Information ratio"],
        [
            [labels[k], pct(v["alpha"]), fmt(v["beta"]), fmt(v["information_ratio"])]
            for k, v in s["comparisons"].items()
        ],
    )
    fees = table(
        ["Component", "Cost"],
        [[k.upper(), cash(v)] for k, v in s["fees"].items()]
        + [
            ["Slippage", cash(s["slippage"])],
            ["Combined", cash(sum(s["fees"].values()) + s["slippage"])],
        ],
    )
    tax = table(
        ["FY starts April", "Short-term P&L", "Long-term P&L", "Estimated tax"],
        [
            [r["fy"], cash(r["short"]), cash(r["long"]), cash(r["tax"])]
            for r in s["tax"]
        ],
    )
    trades = table(
        ["FIFO disposals", t["count"]],
        [
            [k, v]
            for k, v in [
                ("Win rate", pct(t.get("hit_rate"))),
                ("Payoff ratio", fmt(t.get("payoff"))),
                ("Profit factor", fmt(t.get("profit_factor"))),
                ("Mean excess", pct(t.get("mean_excess"))),
                ("Median excess", pct(t.get("median_excess"))),
                ("10% trimmed excess", pct(t.get("trimmed_excess"))),
                ("Top lot / net P&L", pct(t.get("top_trade_share"))),
                (
                    "Best name / net P&L · " + t.get("best_symbol", "—"),
                    pct(t.get("best_symbol_share")),
                ),
            ]
        ]
        + [
            [f"P&L excluding top {k}", cash(v)]
            for k, v in t.get("excluding_top", {}).items()
        ],
    )
    ci = table(
        ["95% block bootstrap", "Lower", "Upper"],
        [
            [
                k.upper(),
                fmt(a, ".2%" if k == "cagr" else ".2f"),
                fmt(b, ".2%" if k == "cagr" else ".2f"),
            ]
            for k, (a, b) in s["confidence"].items()
        ],
    )
    note = (
        "Daily TRI data unavailable. The price index excludes dividends, which can overstate relative performance."
        if "price" in s["benchmark"]
        else "The daily TRI includes reinvested dividends."
    )
    info = s["benchmark_info"]
    extra = info["extra_dates"]
    if extra:
        note += f" {len(extra)} index dates outside the trading calendar. Their moves are included at the next shared close."
    policy = s["tax_policy"]
    check = ""
    if info["daily_2025"] is not None:
        check = f" Daily TRI endpoints give {info['daily_2025']:.4%}."
    basket = (
        " · ".join(
            f"{escape(name)} {weight:.1%}" for name, weight in s["weights"].items()
        )
        or "Cash"
    )
    caveat = "Static basket selection carries survivorship bias."
    title = "Delivery portfolio"
    if s.get("strategy"):
        title = escape(s["strategy"].title()) + " · Development screen"
        basket = "30 liquid equities · 60-session median turnover · exit below rank 35"
        caveat = "Historical membership. Rights and schemes of arrangement are unmodelled. Fee and tax assumptions are proxies."
    rights_note = ""
    if "rights" in s:
        caveat = "Historical membership. Reviewed rights use simulated sales or lapse. Schemes of arrangement remain unmodelled. Fees and taxes are proxies."
        rights_note = f"""<section><h2>Rights entitlements</h2><p>Net RE sale proceeds {cash(s["rights"]["net_proceeds"])}. Lapsed tranches {s["rights"]["lapsed_tranches"]}. Claims count toward exposure until disposal. Rights proceeds are excluded from stock FIFO profit and the tax estimate. See <a href="rights.csv">rights ledger</a>.</p></section>"""
    reference = (
        f"""    <h3>Independent check · NIFTY 50 TRI, calendar 2025</h3>
    <p>Compounding 12 published monthly returns yields {ref["computed"]:.4%} against <a href="{ref["source"]}">NSE’s annual figure of {pct(ref["published"])}</a>. Difference {ref["error_bps"]:.2f} bp.{check} This check uses the full calendar year.</p>"""
        if ref
        else ""
    )
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>NSE delivery · {s["first"]} to {s["last"]}</title><style>{CSS}</style><main>
    <header><small>NSE EQUITIES &nbsp;/&nbsp; RESEARCH</small><h1>{title}</h1>
    <p>{s["first"]} to {s["last"]} &nbsp;·&nbsp; {s["sessions"]} sessions &nbsp;·&nbsp; {cash(s["capital"])} starting NAV</p>
    <p>Targets &nbsp; {basket} &nbsp; / &nbsp; Rebalance every {s["rebalance_every"]} sessions</p>
    <div class="cards">{hero}</div></header>
    <section><h2>Growth of capital</h2><p class="warning">{note} {caveat}</p>
    <div class="legend"><span style="color:#007769">● Net after trading costs</span><span style="color:#6755ab">● {s["benchmark"]}</span><span style="color:#996113">● Exposure blend</span></div>
    {chart(nav, {"benchmark": "#6755ab", "blend": "#c98b26", "net": "#007769"}, ",.0f", 290)}
    <h3>Drawdown from peak</h3>{chart(nav, {"drawdown": "#be5239"})}</section>
    <section><h2>Performance</h2>{stats}<p>¹ Longest run below peak in sessions. Risk-free rate {pct(s["risk_free"])}. Gross and doubled costs are separate simulations. Post-tax uses realized gains only.</p>
    {rel}<p>The daily blend uses {pct(s["avg_exposure"])} index exposure and the rest at the risk-free rate.</p></section>
    <section><h2>Monthly net returns</h2>{heatmap(s["monthly"])}<p>Boundary months include only the simulated dates.</p>
    <h3>Rolling Sharpe · 252 sessions</h3>{chart(nav, {"rolling_sharpe": "#007769"}, ".2f")}</section>
    <section><h2>Capital at work</h2><p>Mean exposure {pct(s["avg_exposure"])} · Maximum {pct(s["max_exposure"])} · Annual turnover {pct(s["annual_turnover"])}</p>
    <h3>Exposure</h3>{chart(nav, {"exposure": "#007769"})}<h3>Gross turnover / prior NAV</h3>{chart(nav, {"turnover_rate": "#6755ab"})}
    <p>{s["rejected"]} rejection records including partial orders. First participation limit near {cash(s["capacity"])} assuming linear scaling of planned quantities.</p></section>
    {rights_note}
    <section><h2>Trading costs and closed lots</h2><p>Gross minus net return {pct(s["cost_drag"])}. FIFO excess compares lot returns excluding dividends with index close returns over the holding dates.</p>
    <div class="pair">{fees}{trades}</div></section>
    <section><h2>Post-tax estimate</h2>{tax}<p>Listed-equity scenario with STT added back. Net realized gains by April–March year, {pct(policy["short_rate"])} short-term and {pct(policy["long_rate"])} long-term above {cash(policy["long_exemption"])}, plus {pct(policy["cess"])} cess. No carry-forward, surcharge, other income, dividend tax or sale of remaining holdings. Earlier fee and tax rates are proxies.</p></section>
    <section><h2>Uncertainty</h2>{ci}<p>1,000 circular resamples of 10-session blocks for periods with 20 or more returns. Deflated Sharpe probability {pct(s["deflated_sharpe"])} · {s["trial_count"]} trial Sharpes supplied. A dash marks unavailable or undefined values.</p>
    {reference}</section>
    <footer>Research simulation · Prices in INR · Net results include slippage and fees before tax.</footer></main></html>"""
    (out / "report.html").write_text(html, encoding="utf8")
