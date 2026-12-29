# Design: NSE Trading Strategy Research & Backtesting Framework

**Status:** Draft v0.1 · **Date:** 2026-12-28 · **Market:** NSE cash equities (India)

> New to the jargon? Every term used here is explained in plain English in
> [`GLOSSARY.md`](GLOSSARY.md).

---

## 1. Purpose

This repository is a research lab for systematic trading strategies on Indian equities. It has two
deliverables:

1. **`quant`** — a library for NSE data, event-driven backtesting, Indian cost modelling, and
   statistically honest evaluation.
2. **Evidence** — `docs/RESEARCH_LOG.md`, a chronological record of hypotheses tested, how they
   were tested, and the verdict (including "rejected").

**Definition of success:** the repo can answer *"Does strategy X make money on the NSE after real
costs, and how confident are we that it isn't luck?"* with a reproducible run.
**Explicit non-goal:** a strategy-mining machine that searches thousands of variants until one
fits history.

### Non-goals for now

- Live order routing / broker integration (deferred to a later phase; paper-trading adapter first).
- Intraday execution, latency, HFT, market making (engine stays timeframe-agnostic, but daily is
  the first concrete bar size).
- Options pricing / Greeks, F&O margin modelling (shorting later comes via futures).
- ML models before the baselines and the evaluation harness exist and are trusted.

---

## 2. Decisions locked in

| Decision        | Choice                                                                                       |
| --------------- | -------------------------------------------------------------------------------------------- |
| Market          | NSE cash equities (delivery + intraday), index benchmarks (NIFTY 50 / NIFTY 500)             |
| Timeframe       | Timeframe-agnostic bar engine; first strategies run on daily bars                            |
| Engine          | Custom lightweight event-driven engine owned by this repo                                    |
| Tooling         | `git`, `uv`, Python pinned to 3.12 or 3.13 (system default is 3.14; quant wheels lag)         |
| Core libraries  | `pandas`, `numpy`, `pyarrow`; later `matplotlib`, optional `quantstats`, `pytest`             |
| Config          | TOML files (stdlib `tomllib`), one per experiment; no magic constants in code                 |
| Accounting      | Pre-tax in the engine; Indian capital-gains tax handled in a separate reporting layer         |

---

## 3. Domain notes: trading NSE equities

These are the real-world details that make an NSE backtest honest (or dishonest if ignored).

### 3.1 Session and mechanics

- **Session:** pre-open 09:00–09:15 IST, continuous trading 09:15–15:30 IST, Monday–Friday minus
  exchange holidays. The trading calendar is derived from the data (index bars), not hard-coded.
- **Settlement:** T+1 for equities (T+0 optional for a subset). For daily strategies we model
  sale proceeds as available next trading day; no leverage assumed in cash segment.
- **No overnight shorting in cash.** Long-only for cash strategies. Shorts require F&O (out of
  scope until later); intraday shorts are possible only for intraday strategies.
- **No fractional shares.** Orders are integer quantities; this matters for small capital and
  high-priced scrips.
- **Price bands / circuit limits** (2/5/10/20% depending on scrip; dynamic bands for F&O stocks).
  A stock locked at a circuit cannot be bought/sold. Model as "no fill" or fill at band price.
- **Surveillance segments:** ASM/GSM lists, trade-to-trade (T2T/BE series, delivery-only, no
  intraday), F&O ban list. At minimum, exclude T2T series from intraday universes.
- **Corporate actions:** splits, bonuses, rights, dividends. Raw prices gap down on ex-dates;
  positions and cost basis must be adjusted on the ex-date.

### 3.2 Constraints → backtest consequences

| Real-world constraint              | What the backtest must do                                              | Milestone |
| ---------------------------------- | ---------------------------------------------------------------------- | --------- |
| Cash-segment long-only             | Allow target weights ≥ 0 only; no negative cash                          | M2        |
| T+1 settlement                     | Sale proceeds available from next trading day; no same-day reuse         | M2        |
| Integer shares                     | Round target weights to whole shares; residual stays in cash             | M2        |
| Circuit limits                     | No fill if open is at the band with no liquidity; flag unfilled orders   | M2 (basic) |
| Liquidity                          | Fill size capped at `participation × ADV`; exclude illiquid names        | M2        |
| Corporate actions                  | Apply split/bonus to quantity, dividend to cash on ex-date               | M1–M2     |
| T2T / surveillance / F&O ban       | Point-in-time tradability flags per (symbol, date)                       | M4        |
| STT, stamp duty, DP charges, GST   | Explicit, effective-dated cost model (see 3.3)                           | M2        |
| Capital gains tax                  | FIFO lot ledger → STCG/LTCG report layer                                 | M3        |

### 3.3 Cost model (parameters with effective dates, not constants)

The [M2 engine guide](ENGINE.md) defines the implemented daily delivery assumptions.
The table below gives indicative costs. Historical rates before March 2026 use a proxy.
The [TOML schedule](../configs/costs/nse_delivery.toml) links the sources and controls fills.

| Component                      | Equity delivery                     | Equity intraday                     | Notes                                          |
| ------------------------------ | ----------------------------------- | ----------------------------------- | ---------------------------------------------- |
| Brokerage                      | ₹0 (typical discount broker)        | min(₹20, 0.1%)–0.03% per order      | Broker-specific; parameterise                  |
| STT                            | 0.1% buy + 0.1% sell                | 0.025% sell side only               |                                                |
| Exchange transaction (NSE)     | ~0.00307% both sides                | ~0.00307% both sides                | Revised Mar 2026                               |
| SEBI turnover fee              | ₹10/crore (0.0001%) both sides      | same                                |                                                |
| Stamp duty                     | 0.015% buy side                     | 0.003% buy side                     |                                                |
| GST                            | 18% on (brokerage + txn + SEBI)     | same                                |                                                |
| DP charge                      | ~₹13–25 + GST per scrip on sell day | nil                                 | Flat per scrip/day, not per share; broker-specific |
| IPFT / clearing                | negligible (~₹0.01/crore)           | negligible                          | Optional                                       |

**Worked example — delivery round trip of ₹1,00,000**, ₹0 brokerage:

- Buy leg: STT ₹100 + stamp ₹15 + txn ₹3.07 + SEBI ₹0.10 + GST ₹0.57 ≈ **₹118.74**
- Sell leg: STT ₹100 + txn ₹3.07 + SEBI ₹0.10 + GST ₹0.57 ≈ **₹103.74**, plus DP including GST **₹15.34**
- **Total ₹237.82 ≈ 0.238% of one-way capital**, before slippage.

Implication: every delivery round trip must clear ≈ **0.25% + slippage** just to break even. Ten
full-portfolio round trips a year cost ≈ 2.4% of NAV before slippage. Cost drag is a first-class
output of every report, not an afterthought.

**Slippage / market impact:** base spread cost in bps per symbol liquidity bucket + impact that
scales with participation (e.g. √(order size / ADV) form). Parameters in config; stress at 2× and
3×.

**Tax layer (reporting only, not inside the engine):**

- STCG: 20% on listed equity held ≤ 12 months; LTCG: 12.5% on gains above ₹1.25 lakh per FY
  (plus cess/surcharge). Rates are policy and change → config with effective dates.
- Engine works with FIFO-style lots so the tax layer can classify short vs long term, net gains
  per financial year (April–March), and apply set-off rules approximately.
- Default report shows **pre-tax and post-tax**; strategy ranking should not depend on tax
  assumptions.

### 3.4 Benchmarks

- Primary: **NIFTY 50 Total Return Index**; secondary: **NIFTY 500 TRI** for broader universes.
- Risk-free proxy: 91-day T-bill yield (RBI) or a configurable constant until wired up.
- **Like-for-like comparison:** a long-only strategy that is 60% invested on average should be
  compared against a 60% index / 40% cash blend as well as the 100% index. Otherwise beta looks
  like alpha.

---

## 4. Architecture

```
            ┌──────────────┐     ┌──────────────────┐     ┌─────────────────┐
Data sources│ yfinance NSE │────▶│ data/ (parquet)  │────▶│ DataPortal      │
 (M1)       │ NSE bhavcopy │     │ raw/ + processed/│     │ (point-in-time) │
            │ broker APIs  │     │ + quality checks │     │ as_of = bar t   │
            └──────────────┘     └──────────────────┘     └────────┬────────┘
                                                                   │ bars ≤ t, universe as of t
                                                                   ▼
┌──────────────┐   target weights   ┌──────────────────┐   orders   ┌────────────────────┐
│ Strategy     │───────────────────▶│ Risk / constraints│──────────▶│ Broker             │
│ on_bar(ctx)  │  (at close of t)   │ weights → shares   │           │ fill at open t+1   │
└──────────────┘                    └──────────────────┘            │ slippage + costs   │
                                                                    └─────────┬──────────┘
                                                                              ▼
┌──────────────┐   ┌───────────────────┐   ┌────────────────────┐   ┌────────────────────┐
│ Report       │◀──│ Metrics + stats   │◀──│ Performance / NAV  │◀──│ Portfolio + ledger │
│ (HTML/tears) │   │ perf, significance│   │ equity, exposure   │   │ cash, lots, FIFO   │
└──────────────┘   └───────────────────┘   └────────────────────┘   └────────────────────┘
```

### 4.1 Data layer

Stored as Parquet under `data/` (gitignored). Raw downloads are immutable with fetch metadata
(source, URL, timestamp, checksum); processed tables are derived and rebuildable.

| Table                  | Key                          | Columns (indicative)                                              |
| ---------------------- | ---------------------------- | ----------------------------------------------------------------- |
| `bars`                 | `(symbol, date)`             | split-adjusted OHLCV and vendor adj_close. DataPortal reconstructs execution units |
| `corporate_actions`    | `(symbol, ex_date, type)`    | split/bonus ratio, dividend amount, rights terms                   |
| `instruments`          | `symbol`                     | name, ISIN, listing_date, delisting_date, series, tick_size        |
| `index_bars`           | `(index, date)`              | open, high, low, close, volume (price and total-return variants)   |
| `universe_membership`  | `(universe, symbol, date)`   | point-in-time membership + tradability flags                       |
| `calendar`             | `date`                       | is_trading_day, session open/close (IST)                           |

Key rules:

- **Two price spaces.** Signals and returns use a total-return-adjusted series
  (`close × cumulative adjustment factor`). Orders, fills, cash and charges use **raw prices**,
  with corporate actions applied explicitly on the ex-date. Use only the [portal price conventions](DATA_NOTES.md#3-price-and-adjustment-conventions).
  Before ex-date fills, adjust carried share quantities and open orders for splits, divide
  per-share cost by the same ratio, and credit dividends once on eligible holdings.
  The engine creates a fresh capped portal per session. Strategies may only narrow the cutoff.
- **Point-in-time access only.** Strategies receive data through `DataPortal(as_of=date)` — the
  store itself is not queried directly by strategy code. This makes lookahead a structural bug
  rather than a discipline problem.
- **Survivorship-free universes.** NSE bhavcopy archives include scrips that later delisted, so
  the preferred universe is a point-in-time liquidity filter computed from bhavcopy data
  (e.g. top N by median daily turnover, with a buffer), not "today's NIFTY 500 members".
  Where current index membership is used (M1, for speed), the config must carry an explicit
  `survivorship_bias = true` flag and every report must show it.
- **Calendar from data.** Static baskets retain the M1 vote calendar. M4 uses the [reconciled historical calendar](UNIVERSE.md).

### 4.2 Engine loop (daily mode)

Per trading day `t`:

1. **Close of t (15:30 IST):** build `BarContext` from data with date ≤ t. Call
   `strategy.on_bar(ctx) → target weights`.
2. **Plan orders:** apply risk constraints (max weight per name, max turnover, long-only,
   cash ≥ 0) → convert target weights to integer-share deltas against current holdings at
   close-of-t value (orders sized with a buffer for gap risk).
3. **Open of t+1 (09:15 IST):** broker fills orders at `open[t+1]` ± slippage, subject to
   tradability and participation caps. Deduct all charges; update cash, lots, ledger.
4. **Close of t+1:** mark to market at `close[t+1]`; record NAV, exposure, turnover, cost drag,
   unfilled orders; next iteration.

Rules that make this honest:

- **No same-bar close fills.** A signal computed from close `t` can only trade at `t+1` open or
  later. Market-on-close is not available in the first version.
- **Future-mutation test.** Changing data after `t` must leave decisions at `t` unchanged. With the next
  open, opening tradability and ex-date actions held fixed, later data must also leave fills unchanged.
- **Warm-up period** excluded from performance stats (e.g. 200 bars for a 200-DMA strategy).

### 4.3 Portfolio and ledger

- `Portfolio` holds cash, positions in raw shares, average cost + FIFO lots, and a
  mark-to-market NAV series.
- `Ledger` records every cash movement: `(date, symbol, side, qty, raw_price, gross_value,
  brokerage, stt, exchange, sebi, stamp, gst, dp, slippage, net_cash_flow)`.
- `Broker` is the only component allowed to change positions/cash; strategies return weights and
  never touch accounting.
- Slippage and fill models are pluggable interfaces: start with `OpenPriceSlippage`, later
  `VWAP`, `LimitOrder`, `ParticipationCapped`.

### 4.4 Strategy interface (conceptual)

```python
class Strategy(Protocol):
    def on_bar(self, ctx: BarContext) -> dict[str, float]:
        """Return target portfolio weights as of this bar's close.
        Keys are symbols; values are fractions of NAV (long-only: 0 ≤ w, sum ≤ 1)."""
```

`BarContext` exposes point-in-time `history(symbol, field, n)`, `universe`, `bar_date`,
`is_rebalance_bar()`, and nothing that can see the future. Strategies are pure and deterministic;
they can be unit-tested on synthetic price series.

Built-in first strategies:

- `BuyAndHold(index or basket)` — the benchmark, must exist before anything else.
- `TimeSeriesTrend` — e.g. 200-DMA / 12-month time-series momentum on NIFTY 50 (executed via
  NIFTYBEES ETF or assumed index tracking with costs).
- `CrossSectionalMomentum` — 12-1 month momentum, top decile of the PIT universe, monthly
  rebalance.
- `ShortTermReversal` — weekly reversal on the liquid universe.

### 4.5 Evaluation layer

- `walkforward.py`: rolling train → test splits (e.g. 5y train / 1y test, step 1y), parameters
  chosen only on train data, OOS segments concatenated into one honest track record.
- `experiment.py`: a run = config file + data snapshot + code version → `runs/<run_id>/`
  containing a manifest (`git` commit, config hash, data checksums, seeds, timestamps), metrics
  JSON, equity/trades Parquet, and the HTML report.
- `significance.py`: block-bootstrap confidence intervals for CAGR/Sharpe, **deflated Sharpe
  ratio** (accounts for number of trials), later probability of backtest overfitting (CSCV).

### 4.6 Reporting

[M3 reports](REPORTS.md) live beside each run in the gitignored `runs/` directory. The research log stores the verdict.

- Stats table: CAGR, vol, Sharpe, Sortino, Calmar, max drawdown, time underwater, annual
  turnover, cost drag, average exposure, hit rate, payoff ratio, alpha/beta vs benchmark.
- Charts: equity curve vs benchmark, drawdown, rolling 1y Sharpe, monthly return heatmap,
  exposure and turnover over time.
- Cost breakdown by component, gross vs net vs 2× costs, unfilled-order count.
- Optional: `quantstats` HTML tearsheet (`qs.reports.html(returns, benchmark=..., output=...)`)
  layered on top of our own metrics, since its formulas are equities-generic (252 days, etc.).

---

## 5. Repository layout (target)

```
stock-market/
├─ README.md
├─ pyproject.toml            # uv-managed project; requires-python pinned to 3.12/3.13
├─ uv.lock
├─ .python-version
├─ .gitignore
├─ docs/
│  ├─ DESIGN.md              # this document
│  ├─ GLOSSARY.md            # plain-English definitions of every term
│  └─ RESEARCH_LOG.md        # every experiment: hypothesis → config → result → verdict
├─ configs/
│  ├─ costs/nse_equity_2026-12.toml
│  ├─ universes/
│  └─ experiments/exp-000-buyhold-nifty50.toml ...
├─ src/quant/
│  ├─ data/                  # sources/, store.py, portal.py, calendar.py, quality.py
│  ├─ engine/                # events.py, broker.py, costs.py, portfolio.py, backtest.py
│  ├─ strategies/            # base.py, benchmark.py, trend.py, cross_sectional.py, reversal.py
│  ├─ metrics/               # performance.py, significance.py, report.py
│  ├─ evaluation/            # walkforward.py, experiment.py
│  ├─ tax.py                 # FIFO lots → STCG/LTCG report layer
│  └─ cli.py                 # `quant data sync`, `quant data check`, `quant backtest <cfg>`
├─ tests/
│  ├─ data/                  # invariants on tiny committed fixtures
│  ├─ engine/                # hand-computed trades, cost math, no-lookahead tests
│  └─ strategies/            # signal correctness on synthetic series
├─ notebooks/                # exploration only; never imported by src
├─ data/                     # gitignored: raw/, processed/, cache/
├─ runs/                     # gitignored: one directory per experiment run
└─ reports/                  # gitignored: generated tearsheets / data-quality reports
```

---

## 6. Data sources and data quality

### 6.1 Candidate sources (validate in M1 with a small spike before committing)

| Source                                                  | Provides                                                    | Role                                        | Caveats                                                                                  |
| ------------------------------------------------------- | ----------------------------------------------------------- | ------------------------------------------- | ---------------------------------------------------------------------------------------- |
| **yfinance** (`.NS` tickers, `^NSEI` etc.)              | Daily OHLCV, splits/dividends; some intraday                | Fast prototype, cross-checks                | Unofficial Yahoo scraper; rate limits; occasional bad adjustments/missing bars; `auto_adjust=True` is the default (OHLC already adjusted for splits and dividends) |
| **NSE bhavcopy** (`sec_bhavdata_full`)                  | Official EOD OHLCV, turnover, delivery %, series, all scrips | Source of truth for EOD; survivorship-free raw material | Daily archive files; schema/series codes change; symbol renames; site needs browser-like headers; URL scheme changes periodically — check in M1 |
| **NSE indices site / factsheets**                       | NIFTY 50/500 levels, TRI variants, constituents             | Benchmarks, universe reference              | Historical constituent archives are limited                                                |
| **Broker APIs** (Upstox, Angel One, Fyers, Dhan, Kite)  | Historical candles incl. intraday, instruments, actions     | Intraday phase; paper/live later            | Account + ToS; rate limits; some paid                                                    |
| **Paid data** (EODHD, TrueData, …)                      | Cleaned history, delisted names, PIT constituents           | Only if free sources prove insufficient     | Cost; evaluate after M1                                                                  |

### 6.2 Data invariants (automated checks, run on every sync)

- Uniqueness and order: one row per `(symbol, date)`, strictly increasing dates.
- OHLC sanity: `low ≤ open, close ≤ high`, prices > 0, volume ≥ 0; flag flat/zero-volume bars.
- Calendar alignment: stock dates ⊆ trading calendar; flag lone bars outside it.
- Corporate-action reconciliation: day-over-day close ratio matches split/bonus ratio on ex-dates;
  flag unexplained moves > 35% in liquid names for manual review.
- Split/dividend events from two sources (yfinance `actions=True` vs NSE) compared; mismatches
  reported, never silently patched.
- Coverage report per symbol: first/last date, gap count, zero-volume days.
- Stale-price flags: same close for many consecutive sessions, missing volume.

---

## 7. Research protocol — how we avoid fooling ourselves

Most backtest failures are self-inflicted. The rules below are non-negotiable for any strategy
that gets promoted.

### 7.1 Promotion ladder

| Stage | What happens                                                   | Gate to pass                                                   |
| ----- | -------------------------------------------------------------- | -------------------------------------------------------------- |
| 0     | Idea written in research log with economic rationale           | A reason the edge should exist and persist; expected failure modes |
| 1     | Dev backtest on the development window (e.g. 2007–2019)        | Beats its fair benchmark net of costs; not driven by a few trades |
| 2     | Robustness: parameter neighbourhood (±20% around each param), sub-periods (bull/bear/flat by NIFTY drawdowns), cost stress 1×–3×, slippage sensitivity, PIT universe | Broad plateau, not a spike; profitable at 2× costs; works in ≥ 2 regimes |
| 3     | Walk-forward OOS (rolling train/test)                          | Concatenated OOS Sharpe > benchmark OOS and stable across folds |
| 4     | Holdout window (e.g. 2022–2026), **touched once per strategy family** | Positive net OOS, consistent with walk-forward estimate        |
| 5     | Paper / shadow run on live data (no money), ≥ 3–6 months       | Live slippage and signals match backtest assumptions within tolerance |
| 6     | Small real capital, then scale                                 | Live results consistent; capacity and risk limits respected     |

Most ideas die at stage 1 or 2. That is the system working.

### 7.2 Anti-overfitting rules

- **Pre-register** hypothesis, parameters, universe, window, and success criterion in the
  research log *before* running. No post-hoc parameter changes without a new entry.
- **Count every trial.** Deflated Sharpe ratio uses the number of variants tried in a family;
  the research log tracks this count.
- **Parameter plateaus, not peaks.** A strategy that only works at `lookback=20` and dies at 18
  or 22 is noise.
- **Few parameters.** Every extra parameter is another chance to fit history. Prefer rules with
  an economic story.
- **Report gross and net, and net at 2× costs,** side by side with the benchmark and with a
  like-for-like exposure-matched benchmark.
- **Never tune on the holdout.** One look per family; if it fails, the family is rejected.
- **Sub-period consistency:** break results by NIFTY regime (drawdown > 10% = bear, etc.) and
  check that the edge isn't one lucky year (e.g. 2020 or 2008 alone).
- **Capacity check:** strategy must survive a participation cap (e.g. ≤ 1–5% of ADV) and the
  universe liquidity filter.

### 7.3 Research log entry template (`docs/RESEARCH_LOG.md`)

```
## EXP-000 — <title>
Date / status:   YYYY-MM-DD · proposed | dev-tested | walk-forward | holdout | paper | rejected | parked
Hypothesis:      one or two sentences, falsifiable
Why it could work (edge rationale):
Pre-registered:  configs/experiments/exp-000.toml; window, universe, params, cost model
Trials in family so far: N
Results:         net CAGR / Sharpe / maxDD vs benchmark, cost drag, key fold stats
Verdict:         reject / park / advance to stage <k>
What would change my mind:
```

### 7.4 Known failure modes and guards

| Failure mode              | Symptom                                  | Guard                                                            |
| ------------------------- | ---------------------------------------- | ---------------------------------------------------------------- |
| Lookahead bias            | Great backtest, loses live              | Point-in-time portal, next-open fills, future-mutation tests      |
| Survivorship bias         | Only today's winners in the universe     | Bhavcopy-derived PIT liquidity universe; explicit bias flag otherwise |
| Overfitting / p-hacking   | Works only at one parameter set          | Pre-registration, trial counting, deflated Sharpe, plateaus       |
| Cost blindness            | Edge < 0.3% per round trip               | Full Indian cost model, gross vs net, 2× cost stress              |
| Illiquidity fantasy       | Trades in names you couldn't fill        | Participation caps, liquidity filter, no close-price fills        |
| Bad data                  | Fake crashes from unadjusted splits      | Invariants, CA reconciliation, two-source checks                  |
| Regime luck               | All profit from one year                 | Sub-period splits, bootstrap CIs, walk-forward                    |
| Scope creep               | Engine has 12 features, no results       | Milestones and gates below; ML/options/live only after M5         |
| Tax surprise              | Strategy fine pre-tax, poor post-tax     | Post-tax reporting layer; prefer low-turnover designs             |

---

## 8. Metrics (each report shows all; headline = net, post-cost)

| Metric                         | Question it answers                                        |
| ------------------------------ | ---------------------------------------------------------- |
| CAGR / total return            | How much did it compound?                                  |
| Annualised volatility          | How bumpy?                                                 |
| Sharpe, Sortino, Calmar        | Return per unit of risk / downside risk / drawdown         |
| Max drawdown, time underwater  | Worst peak-to-trough loss and recovery time                |
| Alpha, beta, information ratio | Is it anything more than market exposure?                  |
| Annual turnover, cost drag     | How much does trading cost eat?                            |
| Average / max exposure         | How invested, and when?                                    |
| Hit rate, payoff ratio         | Shape of the return distribution                           |
| Bootstrap CI on Sharpe/CAGR    | Could this be luck?                                        |
| Deflated Sharpe                | Luck-adjusted Sharpe given how many variants were tried    |
| Capacity estimate              | How much capital before ADV caps bite?                     |

---

## 9. Milestones and acceptance criteria

| #   | Milestone                        | Deliverables                                                                                   | Done when                                                                                   |
| --- | -------------------------------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| M0  | Design + skeleton                | This doc, README, `.gitignore`, git repo                                                       | Committed                                                                                   |
| M1  | Data foundation                  | yfinance + bhavcopy loaders, Parquet store, calendar, corporate-action reconciliation, quality report, PIT `DataPortal`, small committed test fixtures | `quant data sync` + `quant data check` run clean on ~10 years of NIFTY 50 stocks + index; invariants pass in CI |
| M1.1 | Data integrity | Historical price units, coverage and cutoff enforcement | Missing symbols fail, split NAV is conserved and future dividends cannot rescale earlier signals |
| M2  | Engine + costs + accounting      | Event loop, broker/slippage, Indian cost model, portfolio + FIFO ledger, constraints           | Hand-computed sample trades match to the paisa; future-mutation test passes; cost tests pass |
| M3  | Metrics, reports, benchmarks     | Performance + significance modules, HTML report, tax layer, BuyAndHold NIFTY 50 baseline       | Baseline report matches NIFTY 50 TRI total return within tracking tolerance; post-tax report renders |
| M4  | First strategies + PIT universe  | Bhavcopy liquidity universe, trend, cross-sectional momentum, short-term reversal              | Each has a research-log entry; results reported gross/net/2× costs with verdicts             |
| M5  | Walk-forward + significance      | Rolling walk-forward runner, bootstrap, deflated Sharpe, experiment manifests                  | At least one strategy family either passes stage 3 or is honestly rejected; runs reproducible from manifest |
| M6+ | Later (only if justified)        | Intraday bars via broker API, F&O shorting + margins, paper-trading adapter                    | Separate design addendum per item                                                           |

---

## 10. Open questions (answer before or during M1–M2)

1. **First strategy family to implement in M4?** Trend (index/TSMOM), cross-sectional momentum, or
   short-term reversal — or all three as calibration?
2. **Data budget:** stay free (yfinance + NSE bhavcopy + broker API) or add a paid source for clean
   history / PIT index constituents?
3. **Universe:** start with NIFTY 50 (fast, liquid, survivorship-biased) and move to Bhavcopy PIT
   liquidity universe in M4, or start directly with the PIT universe?
4. **Intraday:** keep the engine generic now and decide on M6 after daily results, or spike an
   intraday data source early?
5. **Tax depth:** approximate FY-level STCG/LTCG in reports from M3, or keep pre-tax only until a
   strategy actually survives walk-forward?
6. **Assumed starting capital** (e.g. ₹5L / ₹25L / ₹1Cr)? Affects DP charges, integer-share rounding,
   and capacity estimates.

---

## 11. References (accessed 2026-12-28)

- Zerodha charges schedule — https://zerodha.com/charges/
- Upstox brokerage & statutory charges — https://upstox.com/brokerage-charges/
- yfinance docs (price adjustment, `yf.download`) — https://ranaroussi.github.io/yfinance/
- QuantStats docs — https://github.com/ranaroussi/quantstats
- Union Budget 2024 capital-gains changes, FY 2025-26 rates (STCG 20%, LTCG 12.5% above ₹1.25L) —
  e.g. https://www.livemint.com/money/personal-finance/ltcg-and-stcg-key-tax-rules-for-equity-shares-and-mutual-fund-investors-in-fy-202526-11784610220710.html
- NSE India (bhavcopy archives, index factsheets, holiday list) — https://www.nseindia.com/
