# Research note — LosingLoonies (YouTube / GitHub / losingloonies.ca)

> **Code-level companion:** [`losingloonies-code.md`](losingloonies-code.md) — teardown of the actual
> implementation (public repos + public mirrors of his ML codebase) and the concrete replication
> blueprint for this repo.

_Researched 2026-12-28 from public sources only (five parallel reviews: public repos, public
product-page README summaries, video descriptions, website). The sponsor-only repos were **not**
accessed; only what the author publishes about them is summarised (a later pass read his ML
commits found in public mirrors — see the companion note)._

**Channel:** [@LosingLoonies](https://www.youtube.com/@LosingLoonies) ("brain dead physics phd vs
wallstreet") · **Site:** [losingloonies.ca](https://losingloonies.ca) · **Code:** GitHub
[`losingloonies`](https://github.com/losingloonies) and
[`LosingLoonies-Youtube`](https://github.com/LosingLoonies-Youtube) (free repos) + sponsor-only
repos.

**Why this channel is relevant:** it tests trading / ML / alt-data ideas with code and, unusually
for finance YouTube, reports the losses. Many of its later experiments arrive at the same rules we
put in `docs/DESIGN.md` §7 (next-open entries, point-in-time universes, purge + embargo, sealed
holdout, trial counting). It also hands us a ready backlog of experiments to re-run on NSE.

---

## 1. What he has built

| Project | Access | Idea | Result / status |
| --- | --- | --- | --- |
| **Best-MACD-Trading-Validation** | Free repo | Tests a viral "86% win rate" MACD claim on AMZN daily bars (12/26/9, EMA200 trend filter, 2% stop / 3% target) | 42 trades, 61.9% wins, $1,000 → $1,561 over ~21 years (~2.2% CAGR) vs AMZN buy-and-hold $45,819 |
| **Recession-Investing-Experiment** | Free repo | $200 every 14 days into SPY vs pausing contributions on Google-Trends "recession" fear or Sahm rule | DCA $359.2k; Trends $353.8k; Sahm $349.4k from $107k contributions — filters lose to DCA |
| **congress-trading-investigation** | Free repo (Jupyter) | Copy US Congress disclosed trades; disclosure-delay analysis; lobbying/contracts cross-dataset signal | Copying loses to SPY (avg excess −0.27% after delay, 0 costs); "edge" in hold-until-sell is one member's NVDA; cross-dataset signal fails every control |
| **LSTM AI Stock Predictor** (v1→final) | Sponsor (README public) | Conv1D+LSTM ensemble predicting multi-horizon returns; improved "one viewer suggestion at a time" | Final sealed holdout: CAGR 30.4% vs S&P 500 33.5%, beta 0.99, IR −0.08, permutation p = 0.44 → no edge beyond beta |
| **XGBoost / "I Used Trees…"** | Sponsor (README public) | One row per stock-day, tabular features; cross-sectional ranking | Ranks better than the LSTM on AUC, but ≈ breakeven after realistic costs, 85% vol, 63% max DD, index wins risk-adjusted |
| **Jim Cramer Backtest** | Sponsor (README public, dataset $10) | 61,595 Mad Money stock calls (2017–2026) from podcast audio → next-open entry, stats vs matched random controls | ≈ coin flip at 1 month; behind SPY; beat SPY in 2 of 10 years |
| **Truth Social Trading** | Sponsor (README public) | Every Trump post → LLM classifier → enter 2 min after post, 60-min hold | Instant +17.1% summed vs 2-min-late +8.1% vs SPY +28.4%; one post dominates; author calls it not runnable |
| **WallStreetBets / Reddit LLM** | Sponsor (README public) | r/wallstreetbets mentions via Arctic Shift; Monte-Carlo portfolios; LLM sentiment | Jan-2021 long −10.8% (63d); LLM lookahead bug (+51%) disappeared after fix (−49% over 2025) |
| **Glassdoor AI Stock Trader** | Sponsor (README public) | 838k Glassdoor reviews → logistic regression for next-year positive return | AUC 0.763 vs 0.621 baseline on 12 test firms; author calls it weak; strongest feature corr 0.074 |
| **Intrinsic Value Monitor** | Sponsor (README public) | Point-in-time S&P 500 membership + Graham-style intrinsic value screen | Notebooks + portfolio backtest; method public, results not |
| **Satellite / Open Count Index** | Sponsor + free sample repo | Sentinel-2 images of Cushing oil tanks → storage estimate → storage-operator stocks | Single-reading error ~13M bbl vs ~1.5M bbl weekly change; backtest uses EIA as if pre-published; "not a strategy you can actually run" |
| **Astrology / 4chan / Jets** | Sponsor / free summary | Placebo and noise tests (lunar cycles, /biz/ sentiment, corporate jets) | Negative results; astrology turns into a multiple-testing lesson (t = 2.6 → 0.7 out-of-sample; 1 of 200 random cycles made 246%/yr) |
| **Student-Loan-vs-Investing**, **open-count-index-sample** | Free repos | Personal-finance sim; API sample for the satellite index | Not trading strategies |

---

## 2. Methodology — what he does that we designed for

Stated in READMEs / product pages:

- **No-lookahead execution.** Congress "transaction date" variant is labelled the impossible
  false peak; the realistic variant enters **disclosure date + 1 trading day**. Cramer calls air at
  6 pm ET → enter **next open**; the overnight gap is measured but *never counted as strategy
  return*. Truth Social bars are timestamped at minute end; stale prices (>30 min) are skipped.
- **Point-in-time, survivorship-free data.** LSTM rebuilt on a PIT S&P 500 with delisted names;
  Cramer uses delisted/FIGI-aware history; Congress skips symbol-reuse seams and requires a price
  within 7 days of entry.
- **Leakage-safe ML validation.** Purge + embargo (~126 trading days) between train/validation/test;
  non-overlapping window lessons; a **sealed holdout scored once** (`score_holdout.py` refuses a
  second run); 5-seed ensembles with seed noise reported (alpha swung −12% … +6%, sd 5.2 pts);
  validation AUC vs OOS alpha correlation only **+0.09**.
- **Statistical testing.** Permutation test, block bootstrap, multiple-testing haircut, deflated
  Sharpe logic, trial ledger; clustered t-stats by air date; date/size-matched random portfolios;
  Fama-French 5 + momentum regression; 200–10,000 random-portfolio baselines; hold-all-universe,
  bottom-K and single-factor control arms.
- **Costs** are modelled (Cramer 10 bps/side; Truth Social 0.02–0.05%; WSB 3% borrow) but mostly
  as flat bps; no slippage-vs-size, taxes or borrow beyond that — weaker than our NSE cost model.
- **Honest reporting:** READMEs lead with the losing result, separate summed vs compounded
  returns, list limitations before results, label non-runnable "upper bound" backtests.

What the "**My AI Stock Predictor Was Lying to Me**" episode concluded: a year of viewer-driven
"keep it if it worked" iterations was **manual overfitting**. Tuning-years Sharpe 1.16 vs S&P 0.82;
holdout Sharpe 1.45 vs 2.30. After a "one simple change" the model trailed the S&P by ~19.6%/yr on
the tuning years. The model wasn't lying; the selection process was.

---

## 3. What we should adopt — mapped to our milestones

| # | Practice / idea | Source | Where it lands |
| --- | --- | --- | --- |
| 1 | Calendar / data quality gates like our M1 checks; point-in-time universe incl. delisted names and ISIN-based symbol identity | all repos; LSTM | **M4** PIT universe from bhavcopy; instruments/ISIN already stored |
| 2 | Next-open fills, publication-lag handling, timestamp hygiene | Congress, Cramer, Truth Social | **M2** engine (already designed); tests |
| 3 | **Trial ledger + sealed holdout that refuses a second run** | LSTM, Cramer | **M5** evaluation: every config appended to a ledger; holdout scorer writes a lock file; deflated Sharpe uses N from ledger |
| 4 | **Control-arm suite on every strategy**: hold-all universe, bottom-K, single-factor, random same-turnover portfolios, shuffled signals, a placebo strategy that must fail | Congress, Cramer, Satellite, Astrology | **M5** `metrics/significance.py` + validation harness |
| 5 | **"Honest result first" report** generated from a `summary_stats.json` + per-trade CSV; CI checks README numbers against JSON | Cramer, Congress | **M3** reporting (`report.py`, results JSON, tests) |
| 6 | Report medians alongside means, summed vs compounded separately, seed/run dispersion, cluster-robust t-stats by event date | Cramer, LSTM | **M3 / M5** metrics |
| 7 | Replicate the **MACD claim honestly on NSE** (warm-up, next-open, intraday gap fills, stop-first, costs, walk-forward) | MACD repo | **M4** strategy candidate + teaching example |
| 8 | **SIP / cash-bucket harness**: scheduled contributions, pending cash, pause rules on India VIX / drawdown / 200-DMA (lagged!) — no US Sahm/Google-Trends copies | Recession repo | **M4–M5** optional strategy family |
| 9 | **Cross-sectional tabular ML ranking pipeline**: rank labels (forward relative return → percentile), features computable from NSE data, Ridge then LightGBM/XGBoost, purge + embargo = label horizon, top-N long-only, random-portfolio control | LSTM, XGBoost | **M6+**, only after M4–M5 baselines and PIT universe exist |
| 10 | Event / announcement studies: exchange filings with timestamps (results, order wins, capex, regulatory) → reaction at next open / 1d / 5d; later LLM classification of announcement text | Cramer, Truth Social, Congress | **M6+** alt-data module (daily first; timestamps where available) |
| 11 | PIT fundamentals value screen (Graham-style cheapness) from XBRL filings; exclude banks/financials or handle book value carefully | Intrinsic Value Monitor | **M6+** fundamentals module |
| 12 | Placebo / negative-control strategy (random signals) included in the harness so a broken pipeline visibly fails | Astrology | **M5** |

### Things we should **not** copy

- **Sending code as-is**: the public MACD repo has same-close lookahead fills, no warm-up (EMA200
  from 5 rows), close-only exact stop/target fills (gaps ignored), a cash-only equity curve and no
  costs; the recession repo joins same-month Google Trends / revised unemployment to the trading
  day (lookahead), uses a miscalculated Sahm input and SPY price (not total) return; the Congress
  repo has **zero costs**, an uninvestable "daily equal-weight across open trades" curve, unmatched
  holds dropped silently, and step-4 features that use future windows. Use the *ideas*, redo the
  engineering.
- **Deep sequence models (LSTM/Conv1D) on daily bars as a starting point** — his own sealed holdout
  showed nothing beyond market beta; trees ranked better and still landed near breakeven after
  costs. Start with baselines, linear/tree models and rank labels.
- **Next-day direction / return prediction**, deep nets on one stock's price, microcap-only
  universes, or anything selected on validation AUC alone.
- **Reddit/Twitter sentiment trading, Glassdoor/AmbitionBox ratings, satellite/ADS-B alts** — high
  effort, weak or unproven edge, hard-to-get Indian history, ToS/privacy risk.
- **Manual trial counting / manual haircuts**, reusing the same holdout across public iterations,
  and vendor data whose fundamentals are not point-in-time.

---

## 4. Experiment backlog for our NSE repo (ordered)

| Order | Experiment | Milestone | What we expect (to be recorded, not assumed) |
| --- | --- | --- | --- |
| 1 | Buy-and-hold NIFTY 50 (price + TRI when available) vs cash; fair cost/FX-free benchmark | M3 | Baseline every strategy must beat risk-adjusted |
| 2 | MACD "best strategy" claim replication on liquid NIFTY 50 names / NIFTYBEES with honest fills + costs | M4 | Likely no edge after costs; calibration of the harness |
| 3 | 200-DMA / time-series momentum on NIFTY 50 (via NIFTYBEES or index-tracking assumption) | M4 | Classic baseline; test sub-periods & costs |
| 4 | 12-1 month cross-sectional momentum on PIT universe (top decile, monthly) | M4 | Baseline cross-sectional strategy |
| 5 | Short-term reversal (1-week) on liquid universe | M4 | Baseline; cost-sensitive (high turnover) |
| 6 | SIP-pause rules on NIFTY 50 TRI using India VIX / drawdown / 200-DMA, with publication lags | M4–M5 | Probably ≈ DCA or worse — fine |
| 7 | Control suite + placebo runs + walk-forward + deflated Sharpe | M5 | Must show failure on a random strategy |
| 8 | Rank-label tabular ML pipeline (Ridge, LightGBM), features from price/volume/delivery | M6+ | Likely no net edge; report rank-IC by pick age |
| 9 | Announcement event study (results/order wins) with exchange timestamps | M6+ | Event-study evidence first, no trading claim |
| 10 | PIT fundamentals value screen from XBRL | M6+ | Research |

Deferred/skip for now: intraday (needs paid minute data), F&O shorting and margin, options, deep
learning, social sentiment, satellite/jets, foreign event feeds (US Congress/Truth Social are not
NSE-tradeable ideas).

---

## 5. Where we can do better than the channel

- NSE-specific execution stack (STT, stamp duty, exchange/SEBI/GST, DP charges, circuit limits,
  T+1, integer shares, participation caps) vs flat-bps costs.
- Everything public and tested: unit tests + quality gates in CI, deterministic sync with manifests
  and checksums, reproducible experiments.
- Automated trial ledger, holdout lock, multiple-testing haircut; no hand-maintained README numbers.
- Point-in-time NSE universe from bhavcopy data (delisted names included) rather than a hand-built
  ticker list or a third-party PIT S&P 500.

---

## 6. Sources

- Channel: https://www.youtube.com/@LosingLoonies · RSS:
  https://www.youtube.com/feeds/videos.xml?channel_id=UCBMWmHdtdtX_khKBk0_QOMA
- Website: https://losingloonies.ca/about · /products · `/products/<slug>` pages for each project
  (public README summaries), https://losingloonies.ca/cramer
- Public repos: https://github.com/losingloonies/Best-MACD-Trading-Validation ·
  https://github.com/losingloonies/Recession-Investing-Experiment ·
  https://github.com/LosingLoonies-Youtube/congress-trading-investigation ·
  https://github.com/losingloonies/Student-Loan-vs-Investing ·
  https://github.com/losingloonies/open-count-index-sample
- Key videos: "My AI Stock Predictor Was Lying to Me" (2026-11-07) · "I Used Trees to Predict Stock
  Prices" (2026-08-15) · "I Backtested TV's Biggest Stock Picker" (2026-12-19) · "I Backtested
  Congress" (2026-08-01) · "Using Trump's Posts to Trade Stocks" (2026-10-31) · "Using Astrology to
  Predict Stock Prices" (2026-09-26) · "Actually Validating The Best MACD Trading Strategy"
  (2025-11-02) · "I Let Recession Fear Decide When I Invested" (2025-12-24)
