# M3 · Evaluating a delivery basket

From the repository root, after syncing the equity store, run

```powershell
uv run quant data tri
uv run quant backtest configs/experiments/m2_demo.toml
```

Open the printed `report.html` locally. Charts and styling are embedded. Each successful
CLI experiment adds these files to the [execution audit trail](ENGINE.md).

| File | Contents |
| --- | --- |
| `summary.json` | Versioned statistics, financial-year tax estimates, benchmark checks and assumptions |
| `nav.csv` | Daily net, gross, doubled-cost, post-tax, index and blend NAV in INR, with exposures and rolling statistics |
| `trades.csv` | Matched FIFO disposals, allocated STT and holding-period excess returns |
| `report.html` | Offline report rendered from the saved summary and NAV table |

To regenerate HTML from saved results, call `quant.metrics.report.render(Path("runs/<directory>"))`.
An unsuccessful report build leaves the requested output directory available for a retry.

## Benchmark and coverage

`quant data tri` requests one calendar year at a time from
[NSE Indices historical data](https://www.niftyindices.com/reports/historical-data).
It validates all requested local sessions before replacing `data/raw/nifty50_tri.csv`.
Use `--start YYYY-MM-DD --end YYYY-MM-DD` for a partial refresh. Run again after a stock
sync extends the calendar. Without a TRI file, the report explicitly labels the fallback
NIFTY 50 price index. An incomplete or duplicate TRI file fails the run.

The primary baseline buys fractional units of the NIFTY 50 total-return index at the first
evaluation close, with no tracking fees. A separate check compounds the 12
[monthly dashboard returns](../configs/benchmarks/nifty50_tri_2025.csv) and compares
them with the [December 2025 annual figure](https://www.niftyindices.com/Index_Dashboard/Index_Dashboard_DEC2025.pdf).
The tolerance is one basis point for the rounded monthly observations. The full daily
cache also supplies an independent endpoint comparison when both year-end levels exist.

The initial download covered every one of 2,955 local sessions and contained 14 additional
dates. The engine trades only on the local calendar. Benchmark changes across gaps accrue
at the next shared close. See `benchmark_info.extra_dates` for dates within each run.
Reconcile special sessions before interpreting timing-sensitive results.

Optional experiment settings follow. Remove the `tri` line to use the local cache.
The custom CSV must have Date and Total Returns Index columns. ISO dates are preferred.

```toml
[report]
risk_free = 0.0
# tri = "nifty50.csv"  # relative to the experiment
trial_sharpes = []     # annualised Sharpes for the whole search, including this run
```

## Reading the figures

- Net includes trading costs. Gross and stress re-run the same basket with zero and
  twice the fees and slippage coefficients. Different affordable quantities can change
  holdings, so gross minus net return need not equal the sum of cash charges.
- CAGR uses elapsed calendar days and 365.25 days per year. Daily risk metrics use
  252 sessions, sample volatility and a compounded daily risk-free hurdle. Sortino uses
  the root mean square of negative excess returns including zero for other days.
  Underwater duration counts consecutive closes below the running peak.
- Alpha annualises the daily excess-return regression intercept. Information ratio uses
  active return and tracking volatility. The daily index/cash blend uses the run's mean
  exposure ex post. Cash in this comparison earns the hurdle. The engine pays no interest.
- Turnover is traded gross value divided by prior NAV, summed and annualised. Capacity
  scales initial capital to the first binding participation cap using planned orders
  with known ADV. It ignores nonlinear impact and changing share constraints.
- Hit rate and payoff operate on closed FIFO lots. Trade excess compares after-cost lot
  return with the index close-to-close return on its entry and exit dates. Opening fills
  and separate dividend credits limit comparability. Concentration divides by signed net
  realized P&L, so a winning name can have a negative share in a losing portfolio.
- Confidence bands use 1,000 circular bootstrap draws of 10-session blocks with seed 42.
  They describe historical sampling variation. Deflated Sharpe uses sample skewness,
  kurtosis and the dispersion of supplied trial Sharpes under an independent-trials
  approximation. It is unavailable without at least two trial Sharpes. M5 owns the
  experiment ledger, holdout and walk-forward evaluation.

## Tax scenario

The [config](../configs/tax.toml) applies a fixed listed-equity scenario based on
[Income Tax Department guidance](https://www.incometaxindia.gov.in/en/sale-of-shares).
FIFO costs include trading charges. Allocated entry and exit STT are added back for
the gain calculation. The long-term bucket begins after the 12-month anniversary.
Short losses can reduce long gains in the same April–March year. Long losses stay in
the long bucket. The annual long-term exemption is applied after set-off.

The report subtracts estimated liability at the last observed close of each financial
year, including a partial final year. It never changes the engine's available cash.
This scenario excludes other income, carry-forwards, grandfathering, surcharge,
dividend taxation and liquidation of open positions. It is a research estimate.

## M5 walk-forward evaluation

Run from the repo root with the existing development snapshot and archived
M4 inputs. Choose a new output directory for each replay.

```powershell
uv run quant walk-forward --output runs/m51-folds
```

The [locked inputs](../configs/experiments/m5.json) include original M4 run
manifests, frozen strategy TOMLs, fees and seven NAV files. The archived runs,
PIT snapshot and exchange ZIPs are local, gitignored dependencies. Preserve
these files with the output. A fresh checkout alone cannot reproduce the run.
The runner checks input hashes, PIT checksums, rights terms, cost periods,
dates and strategy settings. The output manifest records the source hashes,
library versions, protocol, input hashes and trial Sharpes.

The runner advances one year at a time from 2017 through 2021. No strategy
parameters are estimated. Each replay starts at inception to preserve the
original portfolio state, with the data portal capped at that test year-end.
Every scored net valuation and exposure must match the corresponding archived
history. Gross and doubled-cost series come from the locked M4 rights replays.
The rolling two-year estimation window sets only the cash-mix exposure. The
first such estimate uses scored 2016 closes because of the 252-session warm-up.
No test return enters a test-year weight. Every test return, including the first
move after each prior December close, appears exactly once.

- `report.html` compares all three candidates. `folds.csv` lists the annual
  windows and pre-test weights. `returns-*.csv` has daily simple returns,
  training weights and prior-close regimes. `summary.json` contains the
  complete inference and stability diagnostics.
- Stage 3 uses the full TRI Sharpe as the hurdle. The mix is a secondary
  comparison. The [research log](RESEARCH_LOG.md) records the stability rule.
- The one-sided bootstrap p-value compares resampled gaps minus the observed
  gap to the observed gap, with a one-draw correction. Resampling uses common
  ten-session circular blocks for each strategy and TRI. Holm adjusts the three
  p-values. The percentile intervals are unadjusted. The test does not correct
  for every earlier research decision or regime changes.
- Deflated Sharpe compares the strategy to a selection hurdle using the
  seven observed defensive Sharpes. All are similar, so the dispersion-based
  hurdle is low. These variants are correlated, and the archived 004 and
  007–009 histories predate the rights replay. Interpret DSR separately from
  benchmark superiority. The reported folds are retrospective development
  checks because the same years informed the design of the variants.

## M5 robustness checks

Use the same local inputs as the walk-forward runner. From the repository root,
choose a fresh output directory and run

```powershell
uv run python -m quant.m51 --output runs/m51-repeat
```

The [supplement](M51.md) runs sequentially with shared, date-capped inputs. It checks the locked M5
files and the M4 rights manifests before replay. It generates separate holdings
and cash paths for every scenario from inception. Scoring joins the same five
annual folds, including the return from the last 2016 close. The initial
warm-up, PIT roster and 2021 cutoff are fixed.

- `manifest.json` records inputs, code hashes and original protocol. Grid outputs are under `robustness/`.
  Each named daily CSV contains values from the first scored M4 close,
  including the 2016 history needed for the initial mix weight.
- `summary.csv` reports compounded pre-tax returns and annualized risk.
  The return column uses each row's cost assumptions. The gap is the net
  annualized Sharpe less TRI Sharpe. Stage 3 uses the frozen annual consistency
  rule. Turnover is annualized gross traded value over prior NAV. Fills include
  RE sales and exclude dividends. Rejections include partial orders.
- `folds.csv` and `regimes.csv` give annual and conditional results. Regime
  returns compound only the sessions in the group and do not form a
  separately tradable strategy. `events.csv` records affected holdings at
  prior closes and their rights treatment. Unmodelled holdings stop validation.
- `evidence.json` records daily output hashes, 29 distinct signal trial Sharpes
  and updated deflated Sharpe probabilities. As in the previous evaluation,
  these are selection diagnostics. There is no fresh test sample. Replays,
  execution settings and cost checks do not count as new signal choices.

Use the CSVs and evidence file to reproduce the numerical conclusions.
The local HTML comparison is a separate presentation of the verified run.
