# LosingLoonies — code-level teardown & replication blueprint

_Researched 2026-12-28. Companion to [`losingloonies.md`](losingloonies.md) (strategy/methodology overview). This note is
about **how the code is actually arranged and wired**: project layout, data pipeline, experiment orchestration,
backtest engine, evaluation harness, live-signal path — and exactly what we should copy into `quant`._

**Evidence sources.** Public repos (full code): `congress-trading-investigation`,
`Best-MACD-Trading-Validation`, `Recession-Investing-Experiment`, `open-count-index-sample`,
`Student-Loan-vs-Investing`. Public **mirrors of his deleted/earlier ML codebase** (his commits, verified by
authorship): `hpnyaggerman/stonks` @ `7156a62` (last commit 2026-04-27, "Live Scoring Update, Real Predictions";
full history from `417cdc7` Nov 2025), `patrickmcdo1/Loonie-AI-Stock-Analyzer` @ `f781e41` (v1 + collaborator
fixes), `anton-roos/quant` @ `a1a7c98` (v4 + 21 refactor commits by anton-roos). Sponsor-only repos were **not**
accessed; their architecture comes from the public README reproductions on `losingloonies.ca/products/*` and
video walkthroughs (auto-captions, 21 videos).

**Provenance / licence warning.** The mirrors contain his commits but **no LICENSE file** and the original URLs
now 404. Treat them as **study-only**: re-implement patterns independently; do not paste code, notebooks, data or
config files. (Anton's `bot_config.json` also contains committed API keys — we never reuse that file or those keys.)

---

## 0. TL;DR — the blueprint in one page

How LosingLoonies wires a backtest, in one sentence:

> **A staged pipeline writes plain data artefacts (features → forecasts with probabilities + uncertainty), a thin
> backtest script consumes only those artefacts under a hard out-of-sample gate, results go to per-run `output/`
> folders as trades CSV + equity CSV + `summary_stats.json` + plots, and a separate renderer turns them into
> video charts. Evaluation adds random-baseline clouds, a holdout scored once, and a trial ledger.**

**The 12 things to copy** (details in §5–§6):

1. **One idea per numbered step/file**; thin orchestration scripts, reusable logic in a small `lib/` (or `src/`).
2. **Committed-but-read-only research artefacts**: forecasts, trade logs, equity curves, summary JSON, figures;
   renderers/reports read only saved artefacts and never recompute research.
3. **Forecast contract**: per `(date, ticker, horizon)` — predicted probability (or expected return) **plus
   uncertainty (std)**; saved as one CSV per ticker; backtest reads nothing else.
4. **Hard OOS gate**: backtest refuses to run unless an OOS start exists (`split_info.json` / env override).
5. **Uncertainty-adjusted score** `adj = p − λ·σ` with a minimum threshold; "no candidate" means cash.
6. **Trade log + summary JSON as first-class outputs**, with realised return logged next to the prediction so
   calibration/confidence can be checked afterwards.
7. **Random-baseline clouds**: dozens → hundreds → thousands of random books **run through the same rules**;
   report percentile/z-score, not a single "vs SPY" line.
8. **Multi-seed dispersion** once models enter the picture (single runs are noise).
9. **Champion/challenger decision loop + append-only trial ledger + one-shot holdout scorer that refuses re-runs.**
10. **Independent validation of labels** against an external ground truth (hand-labelled sample, third-party log),
    reporting recall / agreement with *n*; ambiguous rows quarantined in a separate file, never guessed.
11. **Documented house style**: `results.md` with the honest result first, numbered tables/figures, `*.example`
    config templates, data-source attribution, limitations section.
12. **Provenance columns on every row** (event date vs disclosure date, model id, prompt/model version, resolver
    method, confidence) so look-ahead questions can be answered from data alone.

**The 8 things to fix while copying** (his code is a lab notebook, not a production engine):

1. **No same-bar close fills** — he buys at the signal-day close with fractional shares and zero costs. We fill at
   next open, integer shares, NSE costs, T+1, circuit/liquidity caps.
2. **No label leakage across splits** — his public snapshot has no purge/embargo (later private README added it);
   his thresholds/scalers are fit in-sample; one scaler spans all folds.
3. **No hindsight universe** — the public snapshot uses a 350-ticker screener list applied backwards; the private
   README moved to PIT S&P 500; for us: PIT NSE universe (M4).
4. **Random baseline must match the strategy's rules** (schedule, horizons, cash, costs) — his v4 1-day random
   walk is not comparable to a 1-day–6-month threshold strategy.
5. **Portfolios, not single-slot all-in trades** — real NAV, cash, position limits, exposure, turnover, cost drag.
6. **Fail-closed data freshness** — his live script can score a ticker stale by 74 days; optional feeds silently
   zero-filled (train/serve skew).
7. **No silent exception swallowing / cache-by-ticker-only / `.dropna()` survivors**; key caches by request
   signature, validate row counts and schemas, never cache an error.
8. **Reproducibility**: seeds everywhere, manifest (git SHA + config hash + data checksums) per run, no
   `os.listdir`-dependent ordering, committed outputs regenerable by one command.

---

## 1. Evidence base

| Source | What it gives us | State |
| --- | --- | --- |
| `LosingLoonies-Youtube/congress-trading-investigation` | Complete public research engine + notebooks + outputs | 5 commits, MIT (code) |
| `losingloonies/Best-MACD-Trading-Validation`, `Recession-Investing-Experiment`, `Student-Loan-vs-Investing`, `open-count-index-sample` | Small one-script experiments the videos were built on | Public, tiny histories |
| `hpnyaggerman/stonks` @ `7156a62` | **His ML codebase**: `run_backtest_v4.py`, `run_forecast_v4.ipynb`, `run_live_signals.py`, `TrainingData/processor.py`, `featuresPy/`, `models/latest_meta.json`, `signals/`, `test_ideas/classification/` | Mirror, no LICENSE; history `417cdc7`→`7156a62` all authored `losingloonies` |
| `patrickmcdo1/Loonie-AI-Stock-Analyzer` @ `f781e41` (branch `pr-branch`) | v1 snapshot (`bf30d65`) + collaborator fixes by `transcendae` and `patrickmcdo1` | Mirror, no LICENSE |
| `anton-roos/quant` @ `a1a7c98` | v4 (`088dfd1`) + 21 commits refactoring into a `src/` package (Backtester, walk-forward retrain, risk, quality checks, tests) | Mirror, no LICENSE; committed API keys — never reuse |
| `losingloonies.ca/products/<slug>` README reproductions + `/cramer` | Architecture of the sponsor-only repos (LSTM, Cramer, Truth Social, WSB, Glassdoor, Intrinsic Value, Satellite) — Quickstart, layout, commands, changelog | Public page text, README updated Jun–Nov 2026 |
| YouTube watch pages / auto-captions (21 videos) | How the wiring evolved V1→V8→trees→self-improvement→"lying" | Public |
| `stonks` extra branches (`nyagman-dev`, `stock-identity`) | Later v5/identity rewrite by another collaborator (skimmed only) | Mirror, no LICENSE |

Git note: all five public repos have 1–5 commits, single `main`, zero issues/PRs; 46 forks, none with extra
commits. The mirrors are the only public implementation of the ML line.

---

## 2. House style — how he arranges a project

Five generations, each a stage of progressive hardening:

| Generation | Examples | Arrangement |
| --- | --- | --- |
| **A. Single script / notebook** | MACD, Recession, Student-Loan, v1 ML | One notebook or `main.py` + CSVs at root; run by hand; charts inline |
| **B. `lib/` + numbered notebooks + `output/<step>/`** | Congress | `source_code/lib/{backtest,data_quiver,data_massive,brand,animation}.py`; notebooks `1-…`→`4-…`; `5_cross_dataset_signal.py`; `render_5*.py`; `output/<n>-<slug>/` holds `trade_results.csv`, `equity_curve_data.csv`, `summary_stats.json`, rankings; `images/` for README; `audio_engine/` isolated from research |
| **C. Step scripts** | Truth Social | `tools.py` (paths, loaders, `price_at()`, `cluster()`), `download_prices.py`, `step1_clean_posts.py` … `step5_overlay.py`, `make_plots.py`; `data/{posts.csv,labels/,prices/}`, `output/` |
| **D. Package + CLI + reports** | Cramer | `src/cramer/llm.py`; `scripts/{show_calls,fetch_validation_data,make_hand_label_sample,run_full_pipeline.ps1}`; console CLI `cramer feed\|benchmark\|transcribe\|extract\|build\|validate\|backtest`; `data/` committed small tables vs gitignored audio/transcripts; `reports/tables/*.csv`, `reports/figures/*.png` (numbered, light/dark 2560×1440), `results.md`; `pytest`; `pip install -e ".[transcribe,dev]"` |
| **E. ML pipeline split** | `stonks` mirror, private successor | `TrainingData/{downloader,processor,featuresPy}` → `run_forecast_v4.ipynb` → `forecasts/{T}_forecast.csv` + `split_info.json` + `oos_start_date.txt` + `models/latest_*.{keras,pkl,json}` → `run_backtest_v4.py` → `trade_summary_prob_strategy.csv`, `videos/backtest_metrics.json`, `output_plots/` → `run_live_signals.py` → `signals/live_scores_*.csv`, `live_decision_*.csv`; private successor adds `research/{evaluate,gate,score_holdout}.py`, `champion.json`, `ledger.jsonl`, `JOURNAL.md`, `PROTOCOL.md`, `holdout_result.json` |

**Conventions that repeat across every project**

- **One idea per numbered file.** `1-…`, `step1_…`, `0-create_list → 1-produce_data → 2-backtest`; experiments live
  in `test_ideas/<idea>/` with their own backtest script.
- **Small committed outputs vs regenerable data.** CSVs small enough are committed in `output/`/`reports/`;
  raw downloads, audio, transcripts, caches are gitignored (`.env.example` and `config.example.json` committed).
- **README = evidence-first report.** Result first (often the loss), quickstart, repo map, method notes,
  limitations ("three things this backtest is not"), data attribution, disclaimer. Numbers pinned to committed
  JSON/CSV (e.g. Congress `summary_stats.json` ↔ README).
- **Provenance in the data itself.** Cramer `calls.csv` has 16 columns: `air_date, air_time, ticker, direction,
  segment, source, source_url_or_timestamp, raw_text, episode_id, company_spoken, ticker_spoken, figi, confidence,
  resolver_method, t_start_sec, llm_model, notes`. Ambiguous rows go to `calls_ambiguous.csv`, interviews to
  `calls_interviews.csv` — "never guessed". OCI API mirrors this with `photo_taken_utc, tanks_measured, cloudy,
  model_revision, quality, published_utc, replaced_utc` and an `as_of=` point-in-time view.
- **Validation against the outside world.** Hand-labelled samples (Cramer 100 calls, Truth Social 100 posts),
  third-party logs (TheStreet, Kull), EIA actuals for satellite, yfinance cross-checks for Glassdoor — reported
  as recall + direction agreement with *n*, not as vibes.
- **Separate presentation layer.** Congress step 5 + `render_5.py`/`render_5b.py`; stonks `forecast_video_style.py`
  (imported optionally, no-op fallback); Cramer `reports/figures/charts/01_…20_…` + `bad_calls/`.
- **Config by `.example` + env**, never secrets in git. (Mirror exception: early ML commits hard-coded API keys;
  Anton's fork later still committed keys — do not repeat.)

---

## 3. Public repos, line by line

### 3.1 `congress-trading-investigation` — the public research engine

```
source_code/
  lib/backtest.py      # the whole engine: run_backtest, run_backtest_hold_until_sell, equity_curve, politician_stats, summarize
  lib/data_quiver.py   # Quiver REST client: pagination, retries, cleaning, BioGuideID name canonicalisation, alt-data fetchers
  lib/data_massive.py  # Massive/Polygon client, adjusted daily/minute prices, get_price_on_or_after, pickle price cache
  lib/brand.py         # colours + matplotlib rcParams + video specs
  lib/animation.py     # generic line/bar animators + ffmpeg writer (reporting only — never imported by research code)
  1-buy-the-day-they-bought.ipynb, 2-disclosure-delay.ipynb, 3-hold-until-congress-sells.ipynb,
  3-trump-moment.ipynb, 4-cross-dataset-investigation.ipynb
  5_cross_dataset_signal.py, render_5.py, render_5b.py, show_trades.py, prefetch_data.py
output/<n>-<slug>/     # trade_results*.csv, equity_curve*.csv, politician_ranking.csv, summary_stats.json …
```

**Wiring**: fetch (Quiver) → clean (`clean_congress_buys/sells`) → price cache (`dict[ticker → Series]`, pickled,
checkpoint every 100 tickers) → `run_backtest(...)` → `equity_curve(...)` → `summarize(...)` → CSVs/JSON → animation.

**Engine mechanics** (`lib/backtest.py`, 294 lines):

| Function | Behaviour |
| --- | --- |
| `run_backtest(df, price_cache, spy_prices, hold_days=60, entry='transaction'\|'disclosure', allow_open=False)` | Per row: entry date = `TransactionDate` or `ReportDate + 1 calendar day`; price = first close **on or after** that date (entry capped at 7 calendar days of staleness, exits/SPY uncapped). Exit = `entry_date + hold_days` **calendar** days → first close on/after. Returns DataFrame with `EntryDate, ExitDate, EntryPrice, ExitPrice, TradeReturn, SPYReturn, ExcessReturn, Open`. |
| `run_backtest_hold_until_sell(...)` | For each buy, finds the member's first sale of the same ticker **strictly after** the buy's transaction date (`np.searchsorted`); sells are not consumed (N buys → same sell; no quantities); exit = sales `TransactionDate` or `ReportDate + 1`; skips if exit ≤ entry. |
| `equity_curve(results, price_cache, spy_prices, capital)` | Daily equal-weight average of trade-leg returns: for each trade take `pct_change` of closes between `[EntryDate, ExitDate]` (inclusive; entry-day return excluded), map to calendar dates, average across open legs; compound from $10k. **No costs, no cash cap, duplicate legs stack, 100% in one name possible.** SPY = buy-and-hold from first curve day. |
| `politician_stats(results, min_trades=5)` | Per-member mean return, win rate, beat-SPY rate. |
| `summarize(results, curve)` | 12 scalars: trades, tickers, reps, date range, avg trade/SPY/excess, win rate, beat-SPY rate, final portfolio, final SPY. |

**Experiment orchestration**: each numbered notebook is self-contained — literal params (`HOLD_DAYS=60`,
`PRICE_END='2026-07-02'`, `OUT_DIR=../output/<n>-<slug>`) → fetch/clean → price cache → engine → save CSVs/JSON
→ animation cells. `summary_stats.json` keys are hand-assembled per notebook (nb2 nests `engine_v1`, `engine_v2`,
`disclosure_delay`). Notebook 3 (`hold-until-sell`) calls the **transaction→transaction** variant; the committed
`output/2-disclosure-delay/realistic_summary.json` (entry & exit at disclosure+1, plus `avg_excess_without_whitehouse`)
was produced by **uncommitted code** — the README headline comes from an orphan artefact. Step 5 is the cleanest
pattern: fixed 32-name universe, monthly loop computing features `(lobbying 1y, contracts 1y, distinct buyers 180d)`
and forward returns in one pass, cross-sectional z-scores, top-8/bottom-8/single-factor/hold-all arms, Spearman IC,
writes `equity_curves.csv`, `signal_summary.json`, `ticker_summary.csv`; renderers read only those files.

**Strengths to copy**: perfect-info vs actionable entry as paired experiments; per-trade same-window SPY benchmark;
skip-rule accounting (`Open` flag, entry-gap guard, bad-history list); control arms incl. hold-all and bottom-K;
tiny pure-function engine.
**Flaws to fix**: zero costs; leg-average "equity curve"; headline from mean with a one-member outlier (median
excess −2.92%, ex-Whitehouse −2.36%); unconsumed many-to-one sells; caches keyed by ticker only; exceptions
swallowed into empty series; `.dropna()` dropping 5 of 32 tickers silently; hindsight universe; orphan outputs
not regenerable.

### 3.2 The other small public repos

- **MACD** (`MACD Strategy.py`, 6 KB): single loop over `AMZN_daily.csv`; MACD(12,26,9) histogram cross up with
  MACD & signal < 0, close > EMA200 → buy at **same close**, 2% stop / 3% target evaluated on closes only, all-in
  cash compounding, equity recorded as cash (flat during trades), prints "accuracy" = % winning trades. No costs,
  no warm-up, no benchmark. A claim-validation teaching specimen — replicate the claim, not the code.
- **Recession** (`main.py`, 4.5 KB): SIP loop with `value_to_invest` cash pile and `allow` boolean array
  (`always_invest`, `google_trend_boolean`, `evolve_portfolio`, `plot_strategy`); joins same-month Google Trends
  and revised unemployment to trading days (look-ahead); Sahm helper mis-specified (raw min instead of 3-mo avg).
  Useful as a **SIP / cash-bucket harness** pattern later; not as validation.
- **open-count-index-sample**: `fetch_api.py` (stdlib `urllib`, Bearer key, `/api/v1/cushing[/latest]`),
  `plot_sample.py` (errorbar chart, attribution footer), `cushing-sample.csv` (`date, stored, change, plus_minus`
  with explicit uncertainty, README noting rows were **back-computed in Dec 2026**, not published on the dates).

---

## 4. The ML codebase in the mirrors — how *he* wires ML → portfolio → live

Snapshot studied: `stonks` @ `7156a62` (2026-04-27). Files checked out from the mirror; line references are to
that commit.

### 4.1 Layout

| Path | Role |
| --- | --- |
| `TrainingData/downloader.py` | shell-out runner for the four feature fetchers (`python featuresPy/…`, `check=True`) |
| `TrainingData/stockList.csv` | universe: **350 tickers screener dump** (preferreds, SPAC units/warrants, ADRs, delisted names, micro-caps; not PIT S&P 500 at this commit) |
| `TrainingData/featuresPy/stockScrapper.py` | Alpha Vantage `TIME_SERIES_DAILY` → `raw/stocksData/{T}_daily.csv`; append-only incremental; 1 s sleep |
| `TrainingData/featuresPy/markets.py` | same for `SPY`, `VIXY` → `raw/SPY-VIX/` (**VIXY is never read by the notebook** — no VIX feature in the final set) |
| `TrainingData/featuresPy/insiderbuying.py` | SEC EDGAR Form 4 parser (`nonDerivativeTransaction`, codes P/S) → daily net shares/amount |
| `TrainingData/featuresPy/sentiment.py` | Alpha Vantage `NEWS_SENTIMENT`, **one ticker per day**, mean score + article count; resumable |
| `TrainingData/featuresPy/fear_greed_correlation.py` | 126-day rolling correlation of CNN Fear & Greed level with stock daily log return (`min_periods=60`) |
| `TrainingData/processor.py` | raw CSVs + insider + sentiment + `fear_greed.csv` → `processed/stocksData/{T}_daily_processed.csv` (41 columns) |
| `run_forecast_v4.ipynb` | builds datasets → trains Conv1D+LSTM → writes `forecasts/` + `models/latest_*` + `split_info.json` |
| `forecasts/{T}_forecast.csv` | contract to the backtest: `Date, Close, Pred_Prob_{1d,1w,1m,6m}, Pred_Prob_Std_{…}` |
| `run_backtest_v4.py` | OOS portfolio simulation, random baseline, SPY, trade log, metrics JSON, plots |
| `run_live_signals.py` | loads model/scaler/meta, refreshes data, scores latest window, writes `signals/live_scores_*.csv`, `live_decision_*.csv` |
| `test_ideas/classification/` | side experiment: `forecast_v3.ipynb` + `compute_backtest_v3.py` |
| `forecast_video_style.py`, `STYLE.md`, `output_plots/` | presentation layer only |

### 4.2 Data & features (41 at this commit)

- Sources: **Alpha Vantage** (prices, news sentiment), **SEC EDGAR** Form 4 (free), CNN Fear & Greed (manual CSV,
  history from 2011). Whole processed history starts 2011-03-29 because of F&G availability.
- Feature groups (from `processor.py`; order fixed in `models/latest_meta.json`):

| Group | Features |
| --- | --- |
| Price / logs | `close`, `YesterdayClose`, `YesterdayOpenLogR`, `YesterdayHighLogR`, `YesterdayLowLogR`, `YesterdayCloseLogR`, `YesterdayVolumeLogR` |
| Trend (levels!) | `MA10/20/30`, `EMA10/30`, `MACD`, `MACD_Signal`, `BollingerUpper/Lower`, `OBV`, `ZScore` |
| Oscillator | `RSI` (14-day **simple** mean gain/loss, not Wilder) |
| Risk | `Volatility_10/20/30` (std of pct change, not annualised), `volatility_5d/20d` (×√252), `abnormal_vol` (volume z vs 20d), `intraday_range`, `skew_5d`, `overnight_gap` |
| Momentum / calendar | `momentum_5d/20d`, `DayOfWeek`, `DayOfMonth`, `MonthNumber` |
| Insider | `insider_shares`, `insider_amount`, `insider_buy_flag` (sign of net shares; **transaction date**, not filing date; buys+sells netted) |
| Sentiment | `sentiment`, `num_articles`, `sentiment_change`; missing → 0 |
| Market fear | `fear_greed` (level, ffill), `fear_greed_correlation` |

- Version drift (the universe keeps changing — never compare metrics across versions):
  `26720b6` 200 tickers → `088dfd1` V4 1,000 tickers, 39 features, window 90 → `6cab3e7` V6 cut to **300
  tickers** while adding the F&G pair (41; a `df["fear_greed"] = 50.0` overwrite bug wiped rows until `7156a62`
  fixed it with ffill) → `1107c80` window 60 → `0b80a9c` temporarily added 10 `polit_*` columns (51 features)
  with a 1σ threshold → `7156a62` excluded `polit_*` again (back to 41), widened to **350 tickers** (348 with
  data at run time), and fixed date parsing (`format="mixed"`), log(0) volume, zero-division guards, NaN→0 for
  `skew_5d`, inf handling.

### 4.3 Labels, dataset, splits (the leaks we must not copy)

- Targets: forward **log return** `log(close.shift(-h)/close)` for h = 1, 5, 21, 126 ("1d","1w","1m","6m").
- Label: `Class_h = Target_h > threshold_h` where threshold = **that stock's own training-period mean + 1σ**
  (was 2σ before `0b80a9c`); small-sample stocks fall back to whole-file stats including OOS (leak).
- Splits: one static split over global min/max dates (64/16/20 → train 2011-03-29→2020-11-17,
  val → 2023-04-17, OOS → 2026-04-22), written to `split_info.json` and `oos_start_date.txt`.
- Windows: `X = features_scaled[i-60 : i+1]` → **(61, 41)**; training stride 21, inference stride 1; per-stock
  `.npy` cache rebuilt each run.
- Scaler: one `StandardScaler` fit on all train rows of all stocks; used unchanged for val/OOS.
- **No purge/embargo here**: a train window ending 2020-11-17 has its 6-month label realised in mid-2021; validation
  labels realise into OOS. (Private successor README claims 126-trading-day purge/embargo + PIT S&P 500 + 5 seeds.)
- `StockDataGenerator` computes recency weights `exp(-decay·age)`; train sets `use_time_weights=False`, but
  **validation** keeps them, so `val_loss` (early-stopping criterion) is weighted by wall-clock age.

### 4.4 Model & inference

```
Conv1D(32, k=3, relu; input 61×41) → BatchNormalization → MCDropout(0.3)
→ LSTM(64) → MCDropout(0.3) → Dense(32, relu) → Dense(4, sigmoid)
```

Adam (1e-3), binary cross-entropy, AUC metric, batch 128, up to 500 epochs, `EarlyStoppingWithWarmup(start_epoch=15,
patience=50, monitor="val_loss", restore_best_weights)`. `MCDropout` forces `training=True`. An attention layer is
defined but unused. **No seed, no ensemble, single model.** `MC_DROPOUT_SAMPLES=25`: run model 25 times →
`Pred_Prob_h = mean`, `Pred_Prob_Std_h = std`. Because `training=True`, BatchNorm also uses batch statistics at
inference (batch composition changes forecasts). Output rows written per ticker for OOS dates only; note the
forecast ends ~126 sessions before the data end because inference reuses `add_features` + `dropna` (this is the
private-README "inference-truncation bug" class).

### 4.5 `run_backtest_v4.py` — the actual v4 portfolio loop

Config is constants (`initial_value=5000`, `random_runs=50`, `SPIKE_THRESHOLD=0.80`, `MIN_ACCEPTED=0.2`,
`STD_FACTOR=0.00`, horizons `{1d:1, 1w:5, 1m:21, 6m:126}`), no CLI/config file. (The private newer README advertises
env knobs `BACKTEST_OOS_START/HORIZON/REBALANCE_DAYS/TOP_N/MIN_PRICE`; the mirror only reads `BACKTEST_OOS_START`.)

1. **OOS gate**: `BACKTEST_OOS_START` env → else `forecasts/split_info.json["oos_start"]` → else
   `oos_start_date.txt` → else exit 1.
2. **Load forecasts** `forecasts/{T}_forecast.csv` (`usecols`); reject a whole ticker if its max absolute daily
   close change **anywhere in the file** exceeds 0.80 (future-dependent spike filter); compute
   `Actual_LogR_h = log(Close.shift(-h)/Close)`.
3. **Calendar** = sorted union of ticker forecast dates ≥ OOS start (not exchange-calendar-aligned).
4. **Daily loop**: if holding, mark-to-market at close; on `i == exit_idx` book the trade, clear, no same-day
   re-entry; candidates = every `(ticker, horizon)` that day with `adj = prob − STD_FACTOR·max(std, 1e-6) >
   MIN_ACCEPTED`; pick the single max `Adj_Prob`; exit at `min(i + days, n−1)`; buy **all-in at that day's close,
   fractional shares**; no candidate → cash. No costs, slippage, taxes, position limits or horizon risk scaling.
5. **Random baseline**: 50 seeded runs (seed 42) each day drawing a random ticker's `Actual_LogR_1d` — always
   fully invested, 1-day holds, no threshold, no costs (not rule-matched). First return booked at index 0.
6. **SPY**: processed SPY reindexed to the union calendar, forward-filled, normalised to `initial_value`.
7. **Metrics**: CAGR, max drawdown, random mean CAGR/MDD, total-return z-score vs random, empirical percentile vs
   random. No Sharpe/vol/turnover/alpha/trade stats here.
8. **Outputs**: root `trade_summary_prob_strategy.csv` (`BuyDate, SellDate, Ticker, Horizon, DaysHeld, Pred_Prob,
   Pred_Prob_Std, Adj_Prob, Actual_LogR, Actual_Return%`), `videos/backtest_metrics.json` (strategy/random/SPY
   blocks), plots + MP4s.

**Notable bugs/quirks**: same-close fills; future-dependent spike filter; forced last-date exit books a NaN return
yet counts as completed; logged return (`shift(-h)` on ticker rows) can diverge from the union-calendar
mark-to-market; `STD_FACTOR=0` disables uncertainty entirely; random baseline not matched; `os.listdir` ordering
can affect ties; no seed in the model.

### 4.6 `run_live_signals.py`

`--min-accepted 0.2 --std-factor 0.0 --mc-samples 25 [--force-refresh] [--as-of-date]`. Loads
`models/latest_model.keras`, `latest_scalar.pkl`, `latest_meta.json` (`feature_cols` 41, `window_size` 60,
`horizons`); tickers from `stockList.csv`. Checks freshness (expected session = previous business day; missing/stale
→ runs downloader + processor); **no global re-check** — per ticker only `processed_max ≥ raw_max` and last date
`≤ expected`, so a still-stale ticker is scored under today's date (committed `live_scores_2026-04-21.csv` marks
BNY `buy_candidate` with `as_of_close_date=2026-02-06`). Optional feeds zero-filled if absent. Per ticker: last 61
rows → scaler → 25 MC passes → best horizon = argmax(`pred_prob − std_factor·std`) → `buy_candidate` if
`adj_prob > min_accepted`. Writes `signals/live_scores_YYYY-MM-DD.csv` (`run_date, date, as_of_close_date, ticker,
status, best_horizon, best_pred_prob, best_pred_std, best_adj_prob, close`; status ∈ `buy_candidate/no_buy/
missing_processed/processed_stale_vs_raw/insufficient_window`) and a one-row `live_decision_YYYY-MM-DD.csv`
(`decision, reason, ticker, horizon, adj_prob, pred_prob, pred_std`). Quirks: decisions can disagree with same-day
scores; weekend runs emit decisions; stale data can win.

### 4.7 `test_ideas/classification` (v3)

Separate experiment: 90-row window, daily inference, 126-session training stride, global thresholds
`mean + 1.5σ`, backtest over **intersection** dates, no OOS gate, uncertainty `adj_pred = pred − 0.5·std`, buy if
`AdjPred > 0` and normal-CDF confidence ≥ 0.05, single slot, compounds only at exit. It expects
`Pred_LogR_*`/`Pred_LogR_PerDayStd_*` columns while its sibling notebook writes `Pred_Prob_*` → schema mismatch, and
two success counters are never incremented. Example of his "side experiment folder" convention (not a success).

### 4.8 Lineage: v1 → v4 → collaborators → Anton's fork → v5

- **v1 (`bf30d65`, Nov 2025)**: `forecast.ipynb` (regression on log returns, 91-row window, Conv1D(32)-BN-Dropout-
  LSTM(64)-Dropout-Dense(32)-Dense(4, linear), MSE, patience-25 early stopping) + `forecasting_backtest_Predictor.py`
  (one global slot, all-in, long-only, no costs; score `Pred_LogR_h − 0.5·std`; top candidate if adjusted > 0;
  hold `days` bars; `account_value *= exp(Actual_LogR)`). **Fatal bug**: `make_forecast` overwrote the mean column
  with the std and the backtest read a column name that was never written → std = 0 and the "confidence gate"
  always passed. `_v2.py` adds spike rejection (>30% daily), common-date intersection, a probability gate (also
  degenerate), a 100-run random baseline and an MP4.
- **v4 (`088dfd1`, 2025-12-11, "Dr. Loonies") sits directly on `bf30d65`** (no intermediate commits): it touched
  only `TrainingData/featuresPy/stockScrapper.py` (2 lines), added `run_forecast_v4.ipynb`, `run_backtest_v4.py`,
  `test_ideas/classification/*`, `trade_summary_prob_strategy.csv` and a refreshed processed-data dump;
  `processor.py` is unchanged from v1.
- **`transcendae` (2078348, 2025-11-15)**: fixed the mean/std overwrite (in `forecast_improved.ipynb` only; the old
  notebook was left broken), added a bigger architecture (2×Conv1D(64)+BN, 2×LSTM(128→64), attention, Dense
  64/32/4, combined MSE + directional BCE), `ReduceLROnPlateau`, ModelCheckpoint, 50 MC samples, evaluation metrics
  (directional accuracy, IC, Sharpe/Sortino, max DD, profit factor, uncertainty-error correlation) and argparse /
  JSON outputs for the backtest + `compare_models.py`. **New leakage**: percentile clipping over the full series,
  test-set-mean "baseline". **`patrickmcdo1` (f781e41)**: swapped Alpha Vantage for yfinance, trimmed the universe
  to ~50 names, README rewrite — data pipeline was too brittle/rate-limited.
- **`anton-roos/quant` (fork of `088dfd1`; 21 commits Feb–Mar 2026)**: refactor into `src/{data,models,inference,
  trading,…}`, `tests/` (~1,200 lines pytest), config files. Additions worth studying: a real `BacktestConfig` +
  `Backtester` (~800 lines) with starting equity, `max_concurrent`, `slots_per_type`, `risk_per_trade_pct`, ATR
  stops, global risk cap, slippage 5 bps, swap 1.5 bps/day, `min_accepted=0.50`, uncertainty penalty, horizon
  weights, volatility-percentile gate, correlation filter, **random baseline that mirrors the strategy's entry
  schedule/allocation**, trade-log CSV, Calmar/Sortino/profit factor; `walk_forward_retrain.py` (retrain-due state
  file, champion/challenger by mean validation ROC-AUC, artifact archiving with feature-hash); `src/data/
  quality_checks.py` (row count, NaN%, inf, staleness, feature-hash mismatch, feature-distribution drift);
  `src/risk.py` (`RiskManager`: max open trades, daily loss % breaker, risk-per-trade, mandatory SL; `KillSwitch`);
  `ProbabilityCalibrator` (isotonic/Platt per head, saved to `calibrator.joblib`); uncertainty metrics (entropy,
  mutual information, ECE, Brier, reliability) — several of these are **defined but never imported**; focal loss
  and symbol-embedding changes; 8 sigmoid heads (up + down per horizon). Gaps: `MIN_VAL_AUC=0.55` documented but
  not enforced; static split not true rolling walk-forward; committed secrets in `config/bot_config.json`.
  **Skip**: MT5 bridge/MQL5 EAs, reinforcement_trading, GNN/TFT/EWC modules, forex/crypto symbols.
- **`stonks` branches** (other collaborators, skim only): `nyagman-dev` — v5 rewrite (`run_train_v5.py`,
  `run_backtest_v5.py`, `run_live_signals_v5.py`, 64-dim embeddings, 40 channels, 252-row windows, robust-z scaling,
  tests, 4-member GPU ensemble); `stock-identity` — standalone ticker-identity transformer embedding.
- **Private successor** (public README only): rebuilt on PIT S&P 500 with delisted names, 5-seed ensemble,
  126-trading-day purge/embargo, equal-weight top-25 with 63-day rebalance, `portfolio.py` shared by backtest and
  significance, `run_significance.py` (permutation, block bootstrap, multiple-testing haircut), `research/`
  (`evaluate.py`, `gate.py`, `score_holdout.py` refusing a second run, `champion.json`, `ledger.jsonl`,
  `JOURNAL.md`, `PROTOCOL.md`, `holdout_result.json`), holdout 2025-04-18→2026-07-24 (CAGR 30.4% vs S&P 33.5%,
  p=0.44), "10,000 random baselines", Round 3 kept 1 of 14 trials.

### 4.9 Sponsor-only projects — wiring facts from public README reproductions

- **Cramer** (most engineered): CLI `cramer feed|benchmark|transcribe|extract|build|validate|backtest`;
  pipeline feed(RSS) → transcribe (faster-whisper `large-v3-turbo`) → extract (Ollama `qwen3:8b`, 150-s windows,
  prompt v3, no second verification pass) → build (FIGI-aware ticker resolution **as of air date**, overrides) →
  validate (hand-labelled + TheStreet/Kull agreement) → backtest (next-open entry, overnight gap measured but
  excluded, horizons 1/5/21/63/252, equal-weight overlapping portfolios, 10 bps/side, delisted exit at last print,
  t-stats clustered by air date, date/size-decile matched random control, FF5+momentum, 12-month holdout, variant
  count + Bonferroni). Outputs `results.md`, `reports/tables/*.csv`, numbered `reports/figures/*.png`.
- **Truth Social**: `tools.py` + `step1_clean_posts.py` … `step5_overlay.py` + `make_plots.py`; labels with notes;
  2-min entry lag, bar stamped at minute end, skip stale (>30 min), bursts counted once, costs 0.02%/0.05%.
- **WSB**: `src/` package + `topics/monte_carlo/scripts/random_portfolio_mc.py` + `outputs/v1/<topic>/` +
  `videos/`; Arctic Shift fetch, ticker extraction, 500-run Monte Carlo, FinBERT follow-up with the lookahead `<`
  bug that turned +51% into −49%.
- **Glassdoor**: `glassdoor_stock/{config,features,prices,dataset,train}.py`, `run_pipeline.py build|train|all`,
  `data/processed/{training.csv, tutorial_eval/}`; logistic regression, time split.
- **Intrinsic Value**: three numbered notebooks `0-create_list → 1-produce_data → 2-backtest`, `inputs/`,
  `output/`, `compiled/`, `results/`; PIT membership list + Graham screen; `jupyter nbconvert --execute` headless.
- **Satellite/OCI**: `label_tanks.py`, `measure_tanks.py`, `fetch_prices.py`, `backtest.py`; `backtest --plot
  --ticker PAA`, returns summed not compounded, "beat coin flips" = share of 2,000 shuffled-trade runs below the
  real result, USO control; OCI API adds `as_of=` point-in-time queries and a changelog stating error before/after.

---

## 5. The strategy-wiring patterns distilled

| Pattern | Where seen | Why it matters | How we adopt it |
| --- | --- | --- | --- |
| **A. Saved-artefact contracts** | Congress outputs, stonks `forecasts/*.csv` + `split_info.json`, Cramer `calls.csv` | Backtest/report/live read *only* plain files → reproducible, testable, language-agnostic | `runs/<run_id>/` + `forecasts.parquet` + `SplitManifest`; schema validation before any run |
| **B. Hard OOS gate** | `run_backtest_v4.py` env → `split_info.json` → `oos_start_date.txt` → exit | Backtest physically cannot use in-sample dates | Engine requires `SplitManifest`; refuses forecasts outside `[oos_start, oos_end]` / realised after `oos_end` |
| **C. Uncertainty-adjusted ranking** | `Adj_Prob = Prob − STD_FACTOR·Std`, `MIN_ACCEPTED`, `aux` knobs | Lets the model "do nothing"; turns probability + spread into one score | `score = p − λσ`, per-horizon; `min_score`; cash when no candidate; config knob + sensitivity |
| **D. Trade/decision logs as data** | `trade_summary_prob_strategy.csv`, `live_decision_*.csv`, Cramer `reports/tables/event_returns.csv` | Post-hoc calibration/confidence checks, audit trail | Ledger-derived trades table + forecast-vs-realised join; always written |
| **E. Baseline clouds** | 100 → 500 → 10,000 random books; satellite 2,000 shuffles; astrology 200 cycles | Separates skill from luck/schedule | Matched random-portfolio ensemble (thousands, `SeedSequence`), percentile + CI |
| **F. Paired impossible-vs-actionable experiments** | Congress v1 (`TransactionDate`) vs v2 (`ReportDate+1`) | Shows exactly where the edge comes from / dies | Any event-driven idea: run "event-date" (ceiling) + "public-date" (tradeable) variants |
| **G. Control arms** | Congress step 5: hold-all beats top-8; bottom-8 best; single factors; Cramer matched random | Kills spurious signals fast | Mandatory: equal-weight universe, bottom-K, single-factor, exposure-matched index blend |
| **H. Trial ledger + champion/challenger + one-shot holdout** | `research/{gate,evaluate,score_holdout}.py`, `ledger.jsonl`, `champion.json`; Round 3: 14 trials → 1 kept | Makes overfitting visible and priced in | M5 harness: append-only ledger; DSR uses `len(ledger)`; `score_holdout.py` writes lock + JSON and refuses re-run |
| **I. Fold-aware ML contract** | `split_info.json`, `oos_start_date.txt`, `models/latest_meta.json` (feature list + window), `calibrator.joblib` | Train/serve skew controlled; features documented | `features.py` shared by dataset builder + inference; `meta.json` single source of truth; fold-local scaler/thresholds; purge ≥ horizon |
| **J. Pipeline steps as CLI** | Cramer `cramer feed\|transcribe\|…\|backtest`; Glassdoor `run_pipeline.py build\|train\|all`; Truth Social `step1-5` | Each stage resumable, testable, inspectable | `quant` sub-commands per stage: data → features → train → forecast → backtest → evaluate; thin script per experiment |
| **K. Fail-loud validation** | Cramer validate vs TheStreet/Kull; hand-labelled samples; OCI changelog | Label noise is bounded, not assumed away | Hand-label a random sample of any derived label; report agreement with n; quarantine ambiguous |
| **L. Presentation separate** | `render_5*.py`, `forecast_video_style.py`, Cramer `reports/figures` | Reports never silently recompute research | Report generator reads `summary.json` + artifacts only; tests assert numbers match |

---

## 6. Replication blueprint for `quant` (NSE)

The user's goal: arrange our backtests the way he does, but with honest accounting. This section is the concrete
translation into our repo. It slots into the milestones of `docs/DESIGN.md`.

### 6.1 Experiment & artefact layout

```
configs/experiments/exp-001-trend-nifty50.toml   # ONE idea per config: hypothesis, universe, params, cost scenario, seed
scripts/exp_001_trend_nifty50.py                 # thin wiring only: load config → run_backtest → write runs/<run_id>/
runs/<exp_id>/<run_id>/                          # gitignored, rebuildable
  manifest.json          # git SHA, config text+hash, data checksums, package versions, timestamp, seed, schema_version
  summary.json           # versioned metrics block (the ONLY source for reports/README numbers)
  nav.csv                # date, cash, positions_value, nav, benchmark_nav, exposure, n_positions, turnover, costs
  trades.csv             # ledger-derived closed trades: trade_id, symbol, side, signal_date, fill_date, qty, fill_price, …, realised_pnl
  orders_rejected.csv    # every unfilled order with reason (limit/circuit/no-data/liquidity/stale/…)
  forecasts.parquet      # ML/event strategies only: decision_date, symbol, horizon, prob, sigma, model_id, feature_set_hash
  figures/               # generated ONLY from the artefacts above
reports/                 # curated/committed report copies (small): summary tables, grade for docs
docs/RESEARCH_LOG.md     # hypothesis → config → result → verdict (one entry per experiment)
```

Copy from him: one-idea-per-file, per-run folders with trades + curve + summary JSON, renderers consuming only
artefacts, `*.example` templates, `results.md` honest-result-first. Fix: config-driven instead of literals in
notebooks; notebooks stay scratch only (never the pipeline).

### 6.2 Data & experiment contracts

- **`SplitManifest`** (M5, also written for single-split M4 runs): `fold_id, train_start, train_end, purge_end,
  oos_start, oos_end, data_snapshot_hash, seed, code_commit`. For multi-horizon labels every sample is assigned by
  its **label end date**; any label realising after `train_end` is purged.
- **Forecast artefact** (M6+, defined now): long Parquet `(fold_id, decision_date, symbol, horizon, prob, sigma,
  model_id, feature_set_hash, mc_samples, seed)`. Backtest/live read only this.
- **`summary.json` versioned schema** (M3): fixed keys + `schema_version`; reports and tests read it, nobody
  recomputes numbers in a notebook. Required robustness block (Congress lesson): `top_trade_pnl_contribution`,
  `pnl_excluding_top_1/5/10`, `median_trade_excess`, `trimmed_mean_excess`, hit rate, exposure, turnover, cost drag.
- **Snapshots**: data store already writes checksums (`ParquetStore.checksums()`) → include in every manifest.

### 6.3 M2 engine — how strategies get wired

Copy his forecast-driven flow but make the portfolio real:

- `Strategy.on_bar(ctx: BarContext) -> dict[str, float]` returns target weights (our DESIGN already). Forecast-based
  strategies are an adapter over the forecast artefact: at close `t` read forecast rows with `decision_date == t`
  (never later), score `adj = prob − λ·sigma`, filter `adj > min_score`, rank top-N, build weights (or cash).
- Broker fills at **next open** on raw prices, integer shares, T+1 cash, effective-dated NSE costs
  (`CostModel`), slippage model, participation cap, circuit/no-fill → `orders_rejected.csv` with reasons.
- `Portfolio` maintains cash, FIFO lots, mark-to-market NAV; nothing outside `Broker`/`Portfolio` mutates them.
- Tests: hand-computed trade to the paisa; future-mutation test (change bars after `t` → identical signal at `t`
  and fills at `t+1`); no same-bar fills; determinism given a seed.

### 6.4 M3 metrics & report

- Metrics list to compute from NAV/trades/costs (net, gross, 2× costs): CAGR, vol, Sharpe, Sortino, Calmar, max DD,
  time under water, turnover, cost drag, average/max exposure, hit rate, payoff, profit factor, alpha/beta/IR vs
  NIFTY 50 TRI + exposure-matched index/cash blend, average & median trade excess, trimmed mean, drop-top-k
  sensitivity, concentration (share of PnL from best name).
- Report template copying his READMEs: headline result first (including losses), then summary table, equity curve
  + drawdown, monthly heatmap, turnover/exposure, cost breakdown, benchmark comparison, limitations. Generated
  from `summary.json` + `nav.csv` + `trades.csv` only.

### 6.5 M4 strategies (from his experiment catalogue)

- Claim-replication exp: MACD "86% win rate" on NIFTY 50 liquid names/NIFTYBEES — warm-up 200 bars, signal at close
  → fill next open, stop/target checked intrabar with stop-first and gap-at-open rules, costs, walk-forward; treat
  as an unproven claim.
- Core baselines: 200-DMA/TSMOM; 12-1 cross-sectional momentum; weekly reversal. Each as `configs/experiments/` +
  thin script → run dir → research-log entry with verdict.
- Optional event-study harness patterned on his Truth Social / Congress layouts: dated events → reaction by
  horizon → "event-date" and "public-date+1" paired variants (perfect-info ceiling vs tradeable).

### 6.6 M5 evaluation harness — the crown jewels to copy

- `quant/evaluation/ledger.py`: append-only `ledger.jsonl`; each line `{trial_id, timestamp, hypothesis, config_hash,
  code_commit, seeds, validation_metrics, gate_pass, reason}`. Definition: any challenger config scored on
  validation counts as a trial (seed sweeps of one config = one trial). Deflated Sharpe uses `N = len(ledger)`.
- `quant/evaluation/holdout.py` (`score_holdout`): reads sealed window + champion; refuses to run if
  `holdout_result.json` or `.lock` exists (exit non-zero); writes git SHA, hashes, metrics, timestamp. `--force
  --reason` only appends a labelled new record.
- `quant/evaluation/walkforward.py`: rolling/expanding folds with purge+embargo = max label horizon (+buffer);
  OOS segments concatenated; fold-by-fold stats distribution, not just mean.
- `quant/metrics/significance.py`: (a) **matched random portfolios** — same eligible universe, rebalance dates,
  horizon distribution, cash/exposure path, costs; thousands of runs via `SeedSequence`, report percentile + CI;
  (b) permutation test on scores; (c) block bootstrap (block ≥ horizon) on daily returns; (d) deflated Sharpe;
  (e) rank-IC by pick age (to justify rebalance cadence — his Round-3 finding).
- Mandatory control arms for every strategy report: equal-weight universe, bottom-K, single-factor, index blend.
- Copy the *gate* idea: a challenger replaces the champion on validation only if it beats the pre-registered primary
  metric beyond a noise margin; `JOURNAL.md` records keep/reject with reason.

### 6.7 M6 ML phase — mirror his pipeline, fix his bugs

- **Features**: modular under `src/quant/features/` shared by dataset builder and live scoring; stationary-first
  (log-returns, ratios to close, rolling stats, vol ratios, RSI (Wilder documented), gap, intraday range, volume
  z, calendar flags, market context: NIFTY 50/sector returns, India VIX level/z, breadth); **avoid raw price levels**
  (his MAs/EMA/OBV/close as levels + one global scaler are his biggest modelling weakness); features documented in
  `meta.json` (name order, window, feature-set hash) as single source of truth.
- **Labels**: forward log returns for h ∈ {1, 5, 21} first (126 later); causal threshold = cross-sectional
  universe mean + k·σ computed *for that date* (PIT) or regression target = forward excess return; never a
  per-stock threshold fit over the training span with OOS fallback.
- **Dataset/splits**: 60/15/25 chronological + purge/embargo ≥ max horizon; scalers fit per fold on train only;
  training stride ≥ horizon (avoid near-duplicate overlapping windows); no time-decay weights in validation;
  fixed seeds.
- **Model ladder**: Ridge/logistic → LightGBM/XGBoost → (only if it beats trees on purged validation AUC *and*
  post-cost equity) Conv1D(32,k=3)+LSTM(64) with LayerNorm/frozen-BN at inference, per-horizon sigmoid heads,
  BCE, class weights for rare labels, early stopping on purged val, **5-seed ensemble** reporting mean ± sd;
  MC-dropout mean/std only as an extra uncertainty column; probability calibration (isotonic on validation) and
  reliability/Brier reporting.
- **Outputs**: per-ticker/per-date forecast artifact (prob, σ per horizon), `split_info.json`/`SplitManifest`,
  `models/<model_id>/` bundle; live decisions with `as_of_close_date` (fail closed if stale), trading-day checks,
  next-open execution, paper-trade first.

### 6.8 Copy / redesign / reject (quick reference)

| Copy (patterns) | Redesign (same idea, honest implementation) | Reject (never copy) |
| --- | --- | --- |
| Staged scripts, one idea per numbered file, per-run folders, summary JSON, renderers reading artefacts, provenance columns, ambiguous quarantine, independent label validation, OOS gate, adj-prob score, trade logs, control arms, matched baseline clouds, ledger/champion/holdout, hand-labelled validation, changelog with metric deltas | Single-slot fractional all-in → real portfolio + integer shares + cash; close fills → next-open + costs; 1-day random walk → matched random books; per-stock thresholds → causal cross-sectional labels; static split → purged walk-forward; single model → seed ensemble; global scaler/levels → fold-local/stationary features; freshness auto-refresh → fail-closed | Zero-cost equity curves, leg-average "portfolio", same-bar closes, hindsight universe, full-file filters/thresholds, unpurged overlapping labels, wall-clock validation weights, BatchNorm-on at MC inference, silent exception swallowing, ticker-only caches, `.dropna()` survivors, stale-data BUY signals, committed secrets, unlicensed code/data |

### 6.9 Acceptance tests for the wiring (add to `tests/` as M2–M5 land)

- No-lookahead: future-mutation test on data → past signals/fills unchanged.
- Engine: hand-computed round-trip matches to the paisa (incl. STT, stamp, exchange, SEBI, GST, DP, slippage).
- Holdout lock: second `score_holdout` invocation exits non-zero and does not modify `holdout_result.json`.
- Ledger: appending a trial changes `N` in DSR; deleting a trial is impossible by API.
- Random baseline matching: same rebalance dates/horizon/cash/costs; seeds recorded.
- Report: numbers in generated markdown equal `summary.json` fields.

---

## 7. What remains private / unverifiable

- The successor private repo: `research/` scripts' exact code (holdout lock mechanics, ledger schema), PIT S&P 500
  builder, 5-seed ensemble wiring, `run_significance.py` internals (null construction, block length, haircut
  formula), the actual 14 trials, and post-2026-04-27 code.
- Cramer/Truth Social/WSB/Glassdoor/Intrinsic Value/Satellite repos: only public README summaries + file names —
  no source.
- Whether collaborators' fixes were merged upstream (no — `forecast.ipynb` kept the overwrite bug).
- Live API-key status in Anton's committed config (do not reuse; rotate if ever ours).

---

## 8. Sources

- Repos: https://github.com/LosingLoonies-Youtube/congress-trading-investigation ·
  https://github.com/losingloonies/Best-MACD-Trading-Validation ·
  https://github.com/losingloonies/Recession-Investing-Experiment · https://github.com/losingloonies/Student-Loan-vs-Investing ·
  https://github.com/losingloonies/open-count-index-sample
- Mirrors: https://github.com/hpnyaggerman/stonks (commit `7156a62`) · https://github.com/patrickmcdo1/Loonie-AI-Stock-Analyzer
  (branch `pr-branch`, `f781e41`) · https://github.com/anton-roos/quant (`a1a7c98`)
- Product README reproductions: https://losingloonies.ca/products/{lstm-ai-stock-predictor, jim-cramer-backtest,
  truth-social-trading, wallstreetbets-stock-bot, glassdoor-ai-stock-trader, intrinsic-value-monitor,
  satellite-stock-predictor, open-count-index-sample} · https://losingloonies.ca/cramer
- Videos (auto-captions): aiFpAl3mgGk, q24MVGCUr4w, V2l7cZxUpQs, kRa3PUxNBTM, 1F0gYkk7YYw, XZwnrpSOUvU, Lh1vrIcpJN4,
  AZ-H7Fp2cDk, 70Dj8q_ntCg, noK0IwZAnyE, sUggza6sc5Q, HjZGFlab6OM, 5K9b2CD1dZA, LvUcTBmVCXI, JBLG_ywrca0,
  acPrzDh_Xr0, RNScyMTq-wE, VJm9BBJwMDY, iKJdaNq9AVQ
- OCI: https://opencountindex.com/method · /track-record · /changelog
