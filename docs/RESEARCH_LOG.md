# Research log

## M4 development protocol · registered before first strategy execution

Use the exchange archive from 2018-01-01 through 2019-12-31. The first 252 sessions
are warm-up. Score 2019-01-09 through 2019-12-31, including the three recovered 2019
sessions. Leave later strategy data unused. Each family gets one trial. No retuning.
These short development screens cannot establish persistence.

Select 30 stocks at each close by median traded rupees over 60 consecutive eligible
sessions, keeping incumbents through rank 35. Require EQ and an INE identifier. The
execution store retains prices for exiting names. Reviewed limitations include six
rights or arrangement notices outside the dividend and split model. No assumption
of fills from selling today to buy today. Unfilled amounts expire and are reconsidered
at the next scheduled rebalance. Tie-break equal signals alphabetically.

Use ₹500,000, default delivery fees, 5 bp spread, 20 bp impact coefficient, 1% of
20-session ADV and zero interest on idle cash. Compare gross, net and doubled costs
to NIFTY 50 TRI and its daily blend at mean portfolio exposure. Advance to further
testing only if net beats the blend, doubled-cost return is positive, and realized
FIFO P&L remains positive without the best lot. A miss rejects this configuration
for promotion. A pass warrants more development data before M5.

### EXP-001 · Trend

[Configuration](../configs/experiments/exp-001.toml). Gradual information diffusion
may favor stocks above their 200-session mean total-return close. Every 21 sessions
allocate one thirtieth to each qualifying member. Keep unused slots in cash.
Sideways markets and abrupt reversals can cause repeated losses.

### EXP-002 · Cross-sectional momentum

[Configuration](../configs/experiments/exp-002.toml). Delayed repricing may make past
winners outperform. Every 21 sessions rank by close at t−21 divided by close at
t−252, using total-return prices. Buy the strongest three at equal weights.
Concentration and sudden reversals are the main risks.

### EXP-003 · Weekly reversal

[Configuration](../configs/experiments/exp-003.toml). Temporary selling pressure
may reverse. Every five sessions buy the three weakest five-session total returns
at equal weights. Persistent distress, execution costs and cash settlement can
overwhelm the effect.


## M4 results · 239 scored sessions per trial

The NIFTY 50 TRI returned **13.55%**. All returns below are pre-tax.
The blend is the daily index and cash mix at each run's own mean exposure.

| Trial | Gross | Net | Double costs | Blend | Mean exposure | Max drawdown | Verdict |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| EXP-001 trend | 3.56% | 2.88% | 2.10% | 6.69% | 49.18% | −5.88% | Reject |
| EXP-002 momentum | 17.68% | 16.23% | 14.99% | 10.13% | 74.55% | −11.31% | Continue development |
| EXP-003 reversal | −19.23% | −26.24% | −30.34% | 7.41% | 54.52% | −54.63% | Reject |

- **EXP-001** ended at ₹514,413.77. The trend filter reduced drawdown but lagged
  the blend by 3.81 percentage points. Closed P&L without the best lot was −₹15,554.60.
- **EXP-002** ended at ₹581,131.16. Net beat the blend by 6.10 points and the
  full index by 2.67 points. Closed P&L stayed at ₹45,369.67 without the best lot
  but dropped to −₹13,326.35 without the best five of 26 lots. The 95% block
  bootstrap interval for Sharpe spans −0.98 to 2.90. Eighteen cash-related
  rejections or partial fills lowered exposure. Repeat across longer development
  windows and review concentration before considering promotion.
- **EXP-003** ended at ₹368,791.40. It lost money even at zero costs.
  Annualized gross turnover was 44.73 times NAV, with 94 cash-related rejection
  records. Jet Airways moved from EQ to BE on June 28. The July 1 delivery exit
  of 1,386 shares assumed an opening fill on a day with a single observed price
  of ₹71.20 and 309,010 shares traded. Queue position cannot be verified.

Each family has one parameter trial. The gross and stress runs and deterministic
verification replays use the same rules. No walk-forward, holdout or live verdict
has been issued. Six unmodelled corporate events appear in the snapshot. Neither
of the two rights dates in the scored period had an affected holding at the previous
close. Signals can still include their price effects. No performance-based rule changes
were made after the screen. See [reproduction instructions](UNIVERSE.md).


## EXP-002 extension · registered before rerunning momentum

Does the original signal persist outside the 2019 screen? Keep the signal, ranking,
trade schedule, warm-up, starting cash, fees, slippage, position sizing and all
three original development gates fixed. No parameter search. Count two additional
development executions of the same family, with overlapping data.

- [Primary](../configs/experiments/exp-002-extended.toml) uses the entire 2015–2021
  archive. Run continuously after 252 warm-up sessions, without January resets.
  Moving the start also shifts the 21-session rebalance grid. Inspect individual
  calendar years, concentration and the result excluding the strongest year.
- [Forward continuation](../configs/experiments/exp-002-forward.toml) starts in
  2018 as before and ends in 2021. Require identical net holdings, fills and NAV
  through December 2019. Measure 2020–2021 from the last 2019 close with holdings
  carried forward. This diagnostic must not replace the primary run.
- Keep 2022 onward outside strategy evaluation. These are development results only.

### EXP-002 extension results · reject for promotion

The primary run scored 1,482 sessions from 2016-01-07 to 2021-12-31. Net of
costs and before tax, ₹500,000 became ₹556,220.09. CAGR was 1.80%, Sharpe
0.20 (95% block bootstrap interval −0.54 to 1.01) and maximum drawdown 43.16%.
The daily index and cash blend uses 72.63% mean exposure.

| Period | Gross | Net | Double costs | NIFTY 50 TRI | Blend |
|---|---:|---:|---:|---:|---:|
| 2016 from Jan 7 | −0.45% | −1.81% | −2.93% | 9.61% | 7.12% |
| 2017 | 17.93% | 16.86% | 15.83% | 30.27% | 21.27% |
| 2018 | −13.76% | −14.78% | −15.80% | 4.64% | 3.51% |
| 2019 | 16.54% | 15.09% | 13.71% | 13.48% | 9.82% |
| 2020 | −9.12% | −9.87% | −10.82% | 16.14% | 12.60% |
| 2021 | 10.91% | 9.67% | 8.35% | 25.59% | 18.28% |
| Cumulative | 18.91% | 11.24% | 4.02% | 147.30% | 96.68% |
| Excluding 2017 | 0.83% | −4.81% | −10.20% | 89.84% | 62.18% |

Only the doubled-cost criterion passed. Net lagged the blend by 85.43 percentage
points and realized P&L excluding the best of 169 FIFO lots was −₹131,115.31.
Closed lots exclude dividends and open positions. Only 2019 beat the blend.
Excluding the best year compounds the other annual returns without changing trades.
Cash constraints accounted for all 109 recorded rejections.

The continuation reproduced the original 2018–2019 rosters and scored 2019
orders, rejections, ledger, FIFO, daily holdings and NAV exactly. After the
₹581,131.16 close in 2019, net returns were −4.20% in 2020 and −4.21% in 2021.
Together these two years returned −8.23% versus +45.86% for the TRI. Across
the entire continuation, net was +6.66% versus +47.58% for the blend, doubled
costs returned +3.27% and realized P&L without the best lot was −₹69,975.82.
The original schedule also failed two criteria.

#### Data and execution checks

The primary snapshot covers 1,734 sessions including eight calendar additions
within 2015–2021. Of 2,217 eligible symbols, 91 entered the roster. The build
reconciled 153,022 execution rows and modelled 713 dividends and 47 splits or
bonuses. The audit found an abbreviated JSWSTEEL split, an inclusive ITC payout
and a misspelled KOTAKBANK dividend. Correcting them and replaying left the
orders, ledger and NAV unchanged. All overlapping continuation events matched.
The original run's manifest mislabelled the strategy as `splits` during export.
New manifests record `momentum`. The original files are preserved.

Both net ledgers reconciled to archive closes and cash every session. No affected
shares were held at the prior close for any scored rights or restructuring event
among the 16 exceptions in the primary snapshot. Price changes can still affect
rankings. Historical fees remain proxies. See [reproduction instructions](UNIVERSE.md#momentum-extension).
Keep EXP-002 out of M5 under the registered rules.

## M4 second round · registered before execution

**EXP-002 is retired.** Keep its configurations and reports for replication.
No more tuning or promotion of that signal. M5 remains on hold.

Run one fixed trial per idea on the same 2015–2021 snapshot and 21-session
schedule as the primary extension. Keep the original capital, fees, slippage,
ADV limit, settlement, 252-session warm-up and all three M4 criteria. Each rule
uses only current members with complete total-return closes. Take ten names at
10% each to reduce single-name risk. Ties go alphabetically. Leave empty slots
in cash. Use next-open execution. If fractional bonus entitlements arise, use
whole shares with zero recovery on the fraction and disclose the approximation.
No tuning, year resets or use of 2022 onward. Report annual results, drawdown,
concentration and returns excluding the best year as diagnostics only.

- [EXP-004](../configs/experiments/exp-004.toml) **Low volatility**. Select the
  lowest sample standard deviations of 126 daily simple returns. Stable prices
  may reduce losses in selloffs. Sudden volatility shifts can defeat this rule.
- [EXP-005](../configs/experiments/exp-005.toml) **Near the annual high**. Rank
  highest by current close divided by the maximum of the last 252 closes including
  today. Anchoring to prior highs may delay repricing. This is related to momentum
  and can suffer false breakouts. It is a distinct rule, not independent evidence.
- [EXP-006](../configs/experiments/exp-006.toml) **Low correlation**. Select the
  lowest mean Pearson correlations to the other eligible names over 126 daily
  simple returns. Exclude constant series and undefined scores. Less common
  market exposure may cushion declines, but distressed outliers can dominate.

These are three more trials on previously examined development dates. A pass
only retains a candidate for further research within M4.

### Second round results · all three fail promotion

2016-01-07 through 2021-12-31, 1,482 scored sessions. NIFTY 50 TRI gained
147.30%. Each blend uses that portfolio's mean exposure and cash at zero interest.
All results are cumulative before tax unless labelled by year.

| Trial | Gross | Net | Double costs | Blend | Exposure | Max drawdown | FIFO profit without best lot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| EXP-004 | 124.53% | 117.05% | 110.24% | 124.93% | 88.46% | −25.61% | ₹424,834 |
| EXP-005 | 72.23% | 61.37% | 49.47% | 99.26% | 74.15% | −26.37% | ₹215,776 |
| EXP-006 | −5.85% | −10.02% | −15.17% | 111.43% | 81.09% | −47.56% | −₹97,081 |

| Net return | EXP-004 | EXP-005 | EXP-006 | TRI |
| --- | ---: | ---: | ---: | ---: |
| 2016 from Jan 7 | 3.86% | −2.27% | −0.82% | 9.61% |
| 2017 | 24.30% | 19.06% | 2.88% | 30.27% |
| 2018 | 16.00% | 2.51% | −1.07% | 4.64% |
| 2019 | 9.52% | 13.49% | −21.90% | 13.48% |
| 2020 | 15.59% | 19.13% | 5.14% | 16.14% |
| 2021 | 14.49% | 0.07% | 8.55% | 25.59% |

- **004 · reject.** Its drawdown was smaller than its blend's 34.56%, and Sharpe
  was 1.01 versus 0.96. Even gross return missed the blend. Excluding 2017
  leaves 74.62% net versus 77.94% for the blend. No affected holdings going
  into unmodelled dates. All three screens can still rank on event-affected prices.
- **005 · reject, provisional.** Missed the blend even before costs. Excluding
  2020 leaves 35.47% versus 76.63%. Omitted entitlements affected RELCAPITAL
  (70 shares, 2017-09-05), TATASTEEL (78, 2018-01-31), RELIANCE (46, 2020-05-13)
  and BHARTIARTL (108, 2021-09-27). ICICIBANK's bonus left 191 whole shares
  from 174 on 2017-06-20, dropping 0.4 share.
- **006 · reject, provisional.** Failed all three criteria. Excluding 2021
  leaves −17.10% versus 75.43%. Omitted rights affected PEL (23, 2019-12-30)
  and BHARTIARTL (62, 2021-09-27). ITC's bonus left 214 shares from 143 on
  2016-07-01, dropping 0.5 share. A 331-share JETAIRWAYS exit used the BE
  series on 2019-07-04. Volume was 94,567 shares. Opening depth is unknown.

The initial strict engine stopped on fractional awards for 005 and 006.
Replayed all three with the [registered whole-share rule](ENGINE.md).
Checked net positions, cash and NAV against exchange files on all 4,446
portfolio days and verified 2,356 orders against the schedule and buy universe.
All 207, 231 and 253 rejected quantities respectively were cash-related.
No changes to signals after registration. No M5 testing or holdout evaluation.

Reproduce on the [extended snapshot](UNIVERSE.md#momentum-extension) using fresh output paths.

```powershell
uv run quant backtest configs/experiments/exp-004.toml --output runs/m4-round2-004
uv run quant backtest configs/experiments/exp-005.toml --output runs/m4-round2-005
uv run quant backtest configs/experiments/exp-006.toml --output runs/m4-round2-006
```

## M4 third round · registered before execution

Three related trials using EXP-004 as a common control. Keep the same PIT
2015–2021 snapshot, 252-session warm-up, 21-session decisions, next-open fills,
cash settlement, whole-share bonus convention, capital, liquidity and costs.
No resets, parameter search, M5 evaluation or strategy data from 2022 onward.
On each decision date require 127 complete total-return closes per current
member. Select up to ten names with the lowest sample standard deviations of
126 daily simple returns, breaking ties alphabetically. Apply one change per trial.

- [EXP-007](../configs/experiments/exp-007.toml) **Defensive construction**.
  Give selected stocks weights proportional to inverse volatility. Exclude zero
  volatility before ranking. Allocate 10% per available slot in aggregate, cap
  individual weights at 15% without redistribution. This may limit risk from
  more volatile names but can concentrate exposure in a few quiet stocks.
- [EXP-008](../configs/experiments/exp-008.toml) **Volatility targeting**.
  Scale the 10% slots by min(1, 12% / annualized volatility). Estimate risk
  using the last 63 daily returns of the proposed basket at fixed 10% weights
  and zero-return cash, sample standard deviation times sqrt(252). Use full
  scale at zero volatility. Scaling may reduce drawdowns but miss rebounds.
- [EXP-009](../configs/experiments/exp-009.toml) **Market breadth**.
  Keep the 10% slots only when at least half of all history-qualified current
  members close strictly above their own 100-session average including today.
  Otherwise target cash. Weak participation may precede declines. A monthly
  rule can respond late and incur repeated exit and re-entry costs.

Require net return above each run's daily TRI/cash blend at mean exposure,
positive doubled-cost return and positive realized FIFO profit excluding the
best lot. A miss rejects promotion. Relative performance against 004, annual
returns and drawdowns are diagnostics only. These trials reuse development
history and cannot establish out-of-sample performance.

### Third round results · reject all three for promotion

Scored 2016-01-07 through 2021-12-31. NIFTY 50 TRI gained 147.30%.
All three missed the exposure-matched blend, remained positive with double
costs and earned positive realized FIFO profit excluding the best lot.
The table shows cumulative pre-tax returns and gaps calculated before rounding.

| Trial | Gross | Net | Double costs | Blend | Gap (pp) | Mean exposure | Max drawdown | FIFO profit ex best |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 004 control | 124.53% | 117.05% | 110.24% | 124.93% | −7.87 | 88.46% | −25.61% | ₹424,834 |
| 007 inverse volatility | 131.99% | 124.61% | 117.64% | 125.37% | −0.76 | 88.70% | −25.34% | ₹461,840 |
| 008 volatility target | 106.82% | 99.73% | 91.79% | 111.79% | −12.05 | 81.29% | −24.22% | ₹381,647 |
| 009 breadth | 67.53% | 61.62% | 55.54% | 75.48% | −13.86 | 59.60% | −15.98% | ₹209,937 |

| Net return | 007 | 008 | 009 | TRI |
| --- | ---: | ---: | ---: | ---: |
| 2016 from Jan 7 | 4.53% | 0.83% | 0.67% | 9.61% |
| 2017 | 27.47% | 24.63% | 22.91% | 30.27% |
| 2018 | 14.78% | 14.09% | 1.21% | 4.64% |
| 2019 | 9.24% | 10.54% | −1.69% | 13.48% |
| 2020 | 16.90% | 6.57% | 14.67% | 16.14% |
| 2021 | 15.01% | 18.26% | 14.47% | 25.59% |

- **007** improved on the control by 7.56 percentage points with similar
  exposure. Gross beat the blend, but costs erased the lead. The cap bound on
  five of 71 decisions. The broker initially caught floating-point weights
  exceeding 100% by a rounding residual. The replay rounded inverse weights
  down to 12 decimal places with the same budget check and parameters.
- **008** scaled down on 39 decisions. Annualized realized volatility was
  12.78%. Target exposure fell to 26.77% on 2020-04-09 and stayed below
  28% on the May and June decisions. In 2020 it gained 6.57% versus the
  control's 15.59%.
- **009** targeted cash on 23 decisions, including March through June 2020.
  It had the smallest drawdown, but lagged even its lower-exposure blend.

The three runs selected the same stocks as the control when invested.
The EXP-004 replay matched the prior orders, rejections, holdings, NAV series,
ledger, splits and FIFO files byte for byte. Reconciled 4,446 daily valuations
to archive closes and checked 2,007 orders for scheduling and buy eligibility.
All rejected quantities were cash-related. The three net books each received
49 LT shares from 33 on 2017-07-13, discarding a half-share entitlement.
No affected net positions were held immediately before the unmodelled events.
Event-related prices can still affect signals. No retuning or M5 testing.

To replay on the existing snapshot, choose unused output directories.

```powershell
foreach ($id in "004","007","008","009") {
    uv run quant backtest "configs/experiments/exp-$id.toml" --output "runs/m4-round3-$id"
}
```

## M4 fourth round · registered before execution

**EXP-007 is retired.** Its saved net ledger and summary are the historical
comparison only. Does reducing small trades or delaying marginal replacements
lower turnover enough to preserve performance after costs?

Three fixed, related trials. Same 2015–2021 PIT panel, 252 warm-up sessions,
21-session decision schedule, ₹500,000, next-open execution, whole-share bonus
rule, cash settlement, ADV, slippage and fees. Rank current members with 127
complete total-return closes by increasing positive sample volatility of 126
daily returns, ties alphabetical. Ten slots, inverse-volatility sizing over
selected names, 10% aggregate budget per filled slot, 15% target cap without
redistribution. Use actual holdings at each decision close in each cost scenario.

- [EXP-010](../configs/experiments/exp-010.toml) **Bands only**. Select the top
  ten. Skip resizing a continuing holding when absolute drift from target is
  at most two percentage points of NAV. Outside the band trade to target.
  Always allow entries and exits. Small weights may drift above the target cap.
- [EXP-011](../configs/experiments/exp-011.toml) **Retention only**. Retain
  eligible holdings ranked 1–15, then fill vacant slots in rank order up to
  ten. Resize normally. This can keep names whose risk has increased.
- [EXP-012](../configs/experiments/exp-012.toml) **Both**. Apply the same
  retention rule before sizing and the same band afterward. Skipped sales
  can constrain future buys. No redistribution of suppressed trades.

Report annual two-sided turnover, fills, fees plus slippage, returns, drawdown
and concentration. Keep all three promotion criteria unchanged. Net must beat
the daily TRI and cash blend at mean exposure, doubled-cost return must be
positive and realized FIFO profit must stay positive without the best lot.
No tuning or holdout evaluation. Keep 2022 onward untouched and stay in M4.

### Fourth round results · three numerical passes, two provisional

2016-01-07 to 2021-12-31, 1,482 scored sessions. NIFTY 50 TRI gained 147.30%.
The table shows cumulative pre-tax returns. Each blend uses that run's mean
exposure and cash at zero interest. Gaps use unrounded returns. EXP-007 figures
come from the saved third-round results. No new EXP-007 execution.

| Trial | Gross | Net | Double costs | Blend | Gap (pp) | FIFO profit ex best | Drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 007 retired | 131.99% | 124.61% | 117.64% | 125.37% | −0.76 | ₹461,840 | −25.34% |
| 010 bands | 135.24% | 128.50% | 123.57% | 127.38% | +1.12 | ₹437,941 | −25.48% |
| 011 retention | 154.92% | 149.42% | 141.08% | 133.76% | +15.66 | ₹573,466 | −33.43% |
| 012 both | 160.16% | 154.12% | 151.51% | 135.17% | +18.95 | ₹488,962 | −33.83% |

| Trial | Annual turnover | Reduction vs 007 | Fills | Fees + slippage | Mean exposure |
| --- | ---: | ---: | ---: | ---: | ---: |
| 007 retired | 2.78× | — | 607 | ₹24,421.12 | 88.70% |
| 010 | 2.48× | 10.96% | 252 | ₹19,665.84 | 89.77% |
| 011 | 1.75× | 37.12% | 565 | ₹18,045.35 | 93.11% |
| 012 | 1.49× | 46.48% | 176 | ₹12,905.45 | 93.84% |

Turnover includes both buys and sells relative to prior NAV. Fills exclude
dividends. The band removed many small orders. Retention reduced larger
replacements and changed the stocks held. The combined portfolio also had
higher exposure and deeper losses at its trough. Its ₹147,586.67 final NAV
advantage over 007 exceeds the ₹11,515.67 difference in fees and slippage.
These are different portfolio paths, so the gap cannot be attributed to costs alone.

| Net return | 010 | 011 | 012 | TRI |
| --- | ---: | ---: | ---: | ---: |
| 2016 from Jan 7 | 5.21% | 10.04% | 11.13% | 9.61% |
| 2017 | 27.33% | 31.90% | 31.92% | 30.27% |
| 2018 | 14.94% | 15.86% | 13.34% | 4.64% |
| 2019 | 8.61% | 14.50% | 16.18% | 13.48% |
| 2020 | 17.84% | 11.98% | 13.11% | 16.14% |
| 2021 | 15.95% | 15.68% | 16.38% | 25.59% |

All three lagged their respective blends over 2020–2021 combined. EXP-010
returned 36.64% versus 41.14%, EXP-011 29.54% versus 42.69%, and EXP-012
31.64% versus 43.03%. This is a development diagnostic only.

#### Reconciliation and limitations

Reconstructed all 1,187 orders across 71 decision closes per trial from
point-in-time histories, held shares and closing marks. The bands suppressed
443 otherwise nonzero changes in 010 and 492 in 012. Retention kept positions
outside the top ten on 89 and 92 stock-date pairs in 011 and 012 respectively.
All 4,446 net daily valuations reconciled to exchange closes and ledger cash.
All recorded rejections were cash-related.

- **010 passes** with a narrow lead over the blend. No affected holding preceded
  an unmodelled event. LT's bonus on 2017-07-13 left 55 shares from 37.
- **011 and 012 pass provisionally**. Rights entitlements were omitted for
  RELIANCE on 2020-05-13 (51 and 63 shares held respectively) and BHARTIARTL
  on 2021-09-27 (135 and 138). EXP-012 also held 53 TATASTEEL on 2018-01-31.
  Its ITC and LT bonuses left 226 shares from 151 and 64 from 43 respectively.
  Each fractional half-share received zero recovery.

All signals can still reflect unmodelled price effects. These trials share a
stock selection rule and development history. Resolve the rights treatment
before drawing stronger conclusions. Remain in M4.

Replay on the existing snapshot with unused output paths.

```powershell
foreach ($id in "010","011","012") {
    uv run quant backtest "configs/experiments/exp-$id.toml" --output "runs/m4-round4-$id"
}
```

## M4 rights replay · policy fixed before rerunning EXP-010 through EXP-012

Use the original configurations and frozen 2015–2021 snapshot. This accounting
replay leaves ranking histories, execution rules and all three promotion tests
unchanged. Keep EXP-007 retired. No tuning, M5 or holdout use.

At each rights ex-date take the prior close's actual shares before opening
fills. Floor each tranche separately. No subscriptions, future calls, additional
applications or compensation for fractions. Reject an unreviewed held rights
event. Use the same policy independently in net, gross and doubled-cost books.

- For RELIANCE and BHARTIARTL carry a nonspendable claim from ex-date, marked
  at positive parent close less the full issue price, then at the first quoted
  RE close. Include this value in NAV and exposure. Sell the separate RE at
  the next open using the prior quoted session's volume as the only available
  volume history. Apply the run's slippage and proxy delivery charges. Settle
  proceeds next session. Include the sale in turnover and exclude it from
  parent FIFO lots and the equity-only tax estimate.
- For TATASTEEL record both tranches separately. Without a verified market
  fill or off-market counterparty assume lapse for zero proceeds. Report
  intrinsic value at the ex-date close as a diagnostic only, ignoring deferred
  payment benefits. Do not invent cash, paid-up shares or subscription funding.

These are portfolio accounting assumptions. The signal panel still contains
the price effects of rights and restructurings. A sale at a printed opening
price with modelled slippage does not guarantee an actual fill.

### Rights replay results · all three still pass in M4

Same 1,482 scored sessions from 2016-01-07 through 2021-12-31. Returns are
cumulative and pre-tax. NIFTY 50 TRI gained 147.30%. Each blend uses the
replayed portfolio's own mean exposure. FIFO figures exclude the best equity
lot, open positions, dividends and rights sales.

| Trial | Gross | Previous net | Revised net | Blend | Gap (pp) | Double costs | FIFO ex best |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 010 | 135.24% | 128.50% | 128.50% | 127.38% | +1.12 | 123.57% | ₹437,941.06 |
| 011 | 159.00% | 149.42% | 150.06% | 133.75% | +16.31 | 141.48% | ₹574,446.25 |
| 012 | 160.82% | 154.12% | 154.86% | 135.14% | +19.72 | 151.98% | ₹488,857.85 |

| Trial | Net rights proceeds | Final NAV | NAV change | Max drawdown | 2020–21 net | 2020–21 blend |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 010 | ₹0 | ₹1,142,507.51 | ₹0 | −25.48% | 36.64% | 41.14% |
| 011 | ₹2,581.29 | ₹1,250,294.44 | +₹3,192.94 | −33.43% | 29.88% | 42.69% |
| 012 | ₹2,792.95 | ₹1,274,282.83 | +₹3,660.88 | −33.83% | 32.02% | 43.02% |

No eligible rights arose in any 010 book. Its NAV file reproduced the original
series exactly. Net 011 and 012 first changed on 2020-05-13. Changed cash and
NAV affect later order sizes and fills, so the terminal differences exceed the
RE receipts. All three lagged their respective blends in the last two years
combined. These are development passes only.

#### Terms, prices and net holdings

- [Tata Steel offer](https://www.bseindia.com/downloads/ipo/Project%20Rise%20-%20Letter%20of%20Offer%20-Tata%20Steel%20Ltd_050220181826.pdf)
  on 2018-01-31. The 53 shares in 012 produced eight full-payment rights
  (4/25 at ₹510) and four instalment rights (2/25 at ₹615). At the ₹705.05
  parent close their estimated intrinsic value was ₹1,920.60 in aggregate.
  No verified RE quote was used. Both tranches were declined for zero recovery.
  In the 011 double-cost run, 76 shares produced 12 and six rights, also declined.
- [Reliance issue notice](https://www.ril.com/sites/default/files/2023-01/REG8418052020.pdf)
  on 2020-05-13. One per 15 at ₹1,257. Net holdings of 51 and 63 in 011 and
  012 produced three and four RIL-RE. First close ₹202.15 on May 20. Sale
  on May 21 at ₹211.89 after slippage yielded ₹619.67 and ₹831.33 net.
- [Bharti Airtel announcement](https://assets.airtel.in/teams/simplycms/web/docs/Rights_Issue-Record_date_announcement.pdf)
  on 2021-09-27. One per 14 at ₹535. Replayed holdings of 136 and 138
  produced nine AIRTEL-RE each. First close ₹204.95 on October 5. Sale on
  October 6 at ₹219.89 after slippage yielded ₹1,961.62 per portfolio.

The dates above are exchange ex-dates. Verified config hashes and matched
each original manifest's universe checksums, settings, strategy and fee schedule.
Reconciled all 4,446 net daily marks including claims, cash and unsettled
proceeds against the archived prices. Replays used only the 2015–2021 strategy
window. The original output directories remain intact.

```powershell
foreach ($id in "010","011","012") {
    uv run quant backtest "configs/experiments/exp-$id.toml" --rights --output "runs/m4-rights-$id"
}
```

Use fresh output directories for subsequent replays. See the [engine notes](ENGINE.md#rights-replay).

## M5 · registered before the first walk-forward replay

Evaluate the three frozen M4 rights configurations, EXP-010 through EXP-012,
on development data only. Keep 2022 onward sealed. No tuning, variant selection,
new parameters, subscriptions or family promotion to the holdout. These dates
already informed M4 design. The test folds measure chronological stability,
not independent confirmation. The Stage 2 parameter neighbourhood remains untested.

- Rolling two-calendar-year history followed by one test year. Start with
  2015–2016 and advance one year at a time through the 2021 test. The rules
  fit no coefficients. Keep their rolling 126-return inputs, 252-session
  initial warm-up, original decision clock, open orders, positions, claims
  and cash across boundaries. Recompute net through each test cutoff. Require
  exact agreement with saved M4 rights NAVs. Use those same archived gross
  and double-cost paths. Each test starts at the prior year's last close.
- Primary benchmark is NIFTY 50 TRI. For the investable cash mix, fix exposure
  each January at mean realized exposure from scored closes in the preceding
  two calendar years. Exclude warm-up. No test-year exposure enters that mix.
- Stage 3 requires higher concatenated net Sharpe than TRI and higher net
  Sharpe than TRI in a strict majority of test years (at least three of five).
  Report the mix separately. Use 252 sessions per year and zero cash yield.
  Check prior-close TRI drawdown regimes (<5%, 5–10%, >10%) and omit each
  year in turn as diagnostics. Keep all annual results, including losses.
- Use 10,000 paired circular moving-block draws (10 sessions, seed 42) for
  percentile 95% intervals on Sharpe, CAGR and the Sharpe difference versus
  TRI. Test for positive Sharpe difference with a one-sided centered bootstrap
  and Holm correction across the three candidates at 5%. Separately estimate
  deflated Sharpe with all seven defensive variants (004, 007–012) using
  actual same-date Sharpes, counting each rule once. Use archived returns
  for earlier variants, including retired 007. No new execution of 007.
  Accounting replays and cost scenarios are not new signals. Treat inference
  as diagnostic given repeated development use and correlated variants.

### M5 results · two numerical Stage 3 passes, no significant advantage

Each candidate contributed 1,239 daily returns from 2017-01-02 through
2021-12-31. The initial level was the last 2016 close. All 15 net replays
matched the corresponding M4 rights NAVs and exposures through their cutoffs.
Gross and stress came from the archived rights books. The TRI returned
125.61% with Sharpe 0.999. All returns are cumulative before tax.

| Trial | Gross | Net | Double costs | Training-weight mix | Sharpe | Wins | Stage 3 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 010 bands | 122.33% | 117.19% | 113.86% | 110.20% | 1.163 | 2/5 | Reject |
| 011 retention | 134.44% | 127.25% | 120.61% | 115.42% | 1.105 | 3/5 | Pass |
| 012 both | 133.77% | 129.33% | 127.70% | 116.67% | 1.106 | 3/5 | Pass |

| Annual Sharpe | 010 | 011 | 012 | TRI |
| --- | ---: | ---: | ---: | ---: |
| 2017 | 2.976 | 3.213 | 3.217 | 3.017 |
| 2018 | 1.231 | 1.267 | 1.070 | 0.425 |
| 2019 | 0.785 | 1.181 | 1.303 | 1.011 |
| 2020 | 0.824 | 0.551 | 0.584 | 0.638 |
| 2021 | 1.295 | 1.233 | 1.258 | 1.558 |

| Trial | Sharpe gap | Paired 95% interval | One-sided p | Holm p | Deflated Sharpe probability |
| --- | ---: | ---: | ---: | ---: | ---: |
| 010 | +0.164 | −0.272 to +0.553 | 0.200 | 0.600 | 99.10% |
| 011 | +0.106 | −0.247 to +0.478 | 0.291 | 0.600 | 98.52% |
| 012 | +0.107 | −0.239 to +0.467 | 0.276 | 0.600 | 98.62% |

The high deflated Sharpe probabilities reflect a low selection hurdle across
seven similar variants. Every paired interval includes zero. No candidate
established superior Sharpe versus TRI at 5%, even before adjustment.

Both retention strategies won the same first three years and lost both final
years. Omitting 2018 changes their joined Sharpe gaps to −0.022 and +0.015.
When prior-close TRI drawdown exceeded 10%, their conditional Sharpe gaps
were −0.452 and −0.399. Regime and year omissions are descriptive checks.
Retain 011 and 012 as research candidates only. The numerical Stage 3 result
does not establish Stage 2 robustness or validate performance on unseen years.
EXP-007 stayed retired. No holdout run or paper trading was authorized or run.

[Replay instructions and assumptions](REPORTS.md#m5-walk-forward-evaluation).
The local report and evidence are under `runs/m5-development/`.

## M5 robustness · registered before running EXP-011 and EXP-012

Keep the locked configurations, rights terms, 2015–2021 PIT snapshot, prices,
warm-up, fills and M5 folds. Carry positions and cash from inception and score
2017–2021 from the final 2016 close. Use the original Stage 2 language in
[the design](DESIGN.md#71-promotion-ladder). Look for a broad plateau, profit
at doubled costs and success in at least two regimes. Report the full surface
and both sides of each change without adding a numerical plateau cutoff. No
optimisation, promotion of variants, new holdout observations or Stage 3 changes.

- Vary one strategy parameter at a time by ±20%, rounding sessions to nearest
  integers. Test 101/151 volatility returns, 8/12 slots (equal per-slot budget
  before inverse weighting), rank 12/18 retention, 12/18% weight caps and
  17/25-session intervals. For 012 also test bands of 1.6/2.4 percentage points.
  The disabled band stays disabled for 011. Hold the universe and eligibility
  rules fixed. Count 22 new variants in the defensive ledger. Report Sharpe
  gaps versus TRI, fold wins and the same prior-exposure mix as M5.
- As in M5, classify each day using yesterday's TRI drawdown from its running
  peak since 2015. Below 5% is near peak, 5% through 10% is correction and
  above 10% is bear. Use higher conditional net Sharpe than TRI to indicate
  relative success. Show absolute returns and sample sizes too.
- Independently replay zero, baseline, double and triple all-in trading costs.
  Also double fees alone, spread alone, impact alone and both slippage inputs
  together. Vary execution settings by ±20% individually (16/24 ADV sessions,
  0.8/1.2% participation and 0.4/0.6% reserve). Reprice before each fill,
  respecting cash and position feedback. Report costs and execution diagnostics
  separately from the signal trial count. Compare baseline, gross and 2× paths
  to the locked rights runs. No changes to the existing promotion criteria.

### Robustness results · baseline decisions unchanged

Both frozen strategies meet the Stage 2 development criteria on the registered
one-factor grid. The evidence supports a broad positive Sharpe region with
important sensitivity to portfolio size. This is a qualitative plateau
assessment. No variant replaces either baseline. No joint parameter search,
unseen-data confirmation or change to the Stage 3 significance results.

| Check on 2017–2021 | EXP-011 | EXP-012 |
| --- | ---: | ---: |
| Baseline Sharpe gap vs TRI | +0.106 | +0.107 |
| Neighbours with positive Sharpe gap | 10/10 | 12/12 |
| Range of neighbour gaps | +0.008 to +0.282 | +0.008 to +0.261 |
| Neighbours winning at least three years and positive overall gap | 8/10 | 11/12 |
| Neighbours beating prior-exposure mix on cumulative return | 10/10 | 11/12 |
| Neighbours beating full TRI on cumulative return | 7/10 | 8/12 |
| Neighbours winning at least two regimes | 9/10 | 12/12 |

The 12-slot setting won just two years for both, with a Sharpe lead of
about 0.008. The 101-return window also won just two years for 011.
Changing the 012 band to 1.6 or 2.4 percentage points left gaps of +0.088
and +0.143. This is more consistent than the portfolio-size result.

| Prior drawdown | Sessions | TRI return | 011 return | 011 Sharpe gap | 012 return | 012 Sharpe gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Below 5% | 812 | 61.6% | 73.2% | +0.327 | 73.7% | +0.318 |
| 5–10% | 309 | 14.9% | 19.2% | +0.277 | 18.8% | +0.240 |
| Above 10% | 118 | 21.5% | 10.1% | −0.452 | 11.2% | −0.399 |

The lagged classification includes rebounds after deep drawdowns. Only one
of 22 neighbours beat TRI Sharpe on those sessions. Neither baseline did.

| Cost scenario | EXP-011 return | EXP-012 return |
| --- | ---: | ---: |
| Gross | 134.44% | 133.77% |
| Baseline | 127.25% | 129.33% |
| Double all costs | 120.61% | 127.70% |
| Triple all costs | 119.05% | 123.64% |
| Double fees | 123.28% | 129.99% |
| Double spread | 128.94% | 128.41% |
| Double impact | 129.18% | 129.31% |
| Double spread and impact | 119.90% | 128.39% |

Both remained profitable at twice and three times costs. At double costs,
only 012 exceeded the full index return of 125.61%. At triple costs neither
did. The separate simulations sometimes benefit from a more expensive fill
path because later orders, settled cash and retained holdings can change.
The 0.8% and 1.2% participation limits reproduced baseline NAVs. Changing
ADV windows barely moved results. A 0.4% or 0.6% reserve reduced 012 to
122.54% or 121.60% while 011 stayed within 0.4 percentage points of baseline.

The 29-trial deflated Sharpe probabilities are 97.55% and 97.68%. These
do not establish benchmark superiority. The prior Holm-adjusted p-values of
0.600 and the weak final two annual folds remain important cautions.
[Replay instructions](REPORTS.md#m5-robustness-checks).

The two executions yielded byte-identical daily CSVs for all 50 scenarios,
250 annual folds and 150 regime records. The six baseline, zero-cost and
double-cost daily NAV paths matched their M4 archives. The second execution
also audited 108 affected scenario/event pairs. All used reviewed rights
terms, including the original Tata Steel lapse assumption. None involved
unmodelled holdings. Event effects can still enter ranking histories.
The verified local artifacts are under `runs/m5-robustness-verified/`.

## 2026-12-28 · M5-defensive-stage4-v1 · frozen and sealed

**EXP-012 is the sole primary. EXP-011 is comparison only.** Close the
defensive family at 29 signal variants. No substitution, further tuning or
other candidate. EXP-007 stays retired. The family has used zero of one
permitted holdout looks. This entry authorizes registration only.

The binding [Stage 4 protocol](HOLDOUT.md) and [machine-readable registration](../configs/experiments/m5-holdout.json)
fix a single full 2022–2026 window after separate authorization and complete
data availability. Carry state from inception and use the final 2021 close
as the denominator. Evaluate both roles together. Only EXP-012 determines
the verdict. Require strictly positive cumulative net return, net Sharpe
at least 0.16359428105527402 and net Sharpe less TRI Sharpe
at least -0.2388484593260103. These consistency floors come
from the original lower 95% M5 bootstrap endpoints. A miss rejects the
family. Invalid evaluation blocks advancement. A pass only permits review
for Stage 5. The comparison cannot rescue or veto the primary.

Local SHA-256 anchors, with CRLF normalized to LF

- Registration `9da929338fae422f0d43e5b85ace4d5a6d669bd4429c394245bfe45270ba30fe`
- Verifier `7177db4e441772f1c3576cc3b1cb95e6d5e1e872f33fa69cc2a0a6ee771bc955`

The registration binds 41 text files and 33 development evidence files.
The ordinary named experiment path blocks this family beyond 2021.
Verification and synthetic boundary tests require no holdout observations.

### Stage 4 runner · development rehearsal only

The [runner](STAGE4_RUNNER.md) used the existing 2015–2021 snapshot. We
substituted the 2016-12-30 close as the anchor and 2017–2021 as the five-year
evaluation slice to verify the mechanics against M5. All 1,239 daily returns
per candidate were previously used in development. The rehearsal has no
evidentiary weight for Stage 4, adds no variant and consumes zero family looks.

| Frozen role | Gross | Net | Double costs | Net Sharpe | Gap vs TRI |
| --- | ---: | ---: | ---: | ---: | ---: |
| Primary 012 | 133.77% | 129.33% | 127.70% | 1.106 | +0.107 |
| Comparison 011 | 134.44% | 127.25% | 120.61% | 1.105 | +0.106 |

The illustrative primary rule returned pass. No real family verdict exists.
Both replays matched all frozen development NAV and rights paths. Net order,
position and accounting records matched the archives. The two rehearsals
produced identical SHA-256 hashes for all 48 published payload files. The
latest local evidence is in `runs/stage4-dry/43669173dae9481e93cc6571bb71ef06/`.
Original registration, decision thresholds and candidate configurations
remain unchanged. No release has been authorized and the holdout stays sealed.

## Stage 4 vintage and release rehearsal | 2015-2021 only

The [offline workflow](STAGE4_RELEASE.md) reconstructed the frozen panel from
1,734 dated equity reports and seven annual action files. The roster matched
for 2,217 candidates and 91 historical members. All 153,022 marks, 760 actions
and 16 exceptions matched. Two listed rights events and one lapse event have
reviewed handling. The other 13 retain the stop-if-held rule.

Development case `runs/stage4-vintages/dry/d4923a3147bc4f6c8f8b97cf8a0bc887/`
passed simulated review, approval and verification. All 1,794 archived entries
matched their hashes. The release SHA-256 was
`ac45f7c7145bce952c122dbbfa91ccf153349f44659d172a40b757b4f0a732f5`.
The joint replay `runs/stage4-dry/6d74c666248a4cf49790c4a63e40398b/`
recorded this case and reproduced all 48 published payload files byte for byte
against the preceding rehearsal. No new evidence for promotion. Both trusted
pins remain unset. Zero family looks consumed.

## M5.1 | Development-only audit remediation

The [supplement](M51.md) leaves the registered implementation and all settings
frozen. The run at `runs/m51-verified/` reproduced the five development cutoffs
for each of EXP-010, EXP-011 and EXP-012. The statistics and annual folds matched.
All 50 robustness path hashes, scenario summaries, regimes, event records and
deflated Sharpe evidence matched the original grid.

Simulated case `957329c38498432b8f335fa28eee9cf9` reconciled 945 relevant
notices. There were 708 dividend-only, 42 share-only and five combined notices,
16 exceptions, 172 meetings or voluntary buybacks and two documented exclusions
outside the execution ticker history. The resulting 760 actions match the PIT.

Development rehearsal `runs/stage4-dry/05f300309dfc466d9e14237eece6753d/`
verified all six development prefixes before reservation. Of 48 published files,
45 were byte-identical to the prior rehearsal. HTML now clarifies daily
rebalancing of the cash mix. Three fractional disposal quantities in two
non-net FIFO files differed by less than 3e-26 share under exact arithmetic.
Both complete net books and the joint summary matched byte for byte.
Independent checks reconciled all 8,892 book-days. There was no change to
basis, cash, NAV or the statistical conclusions. No family look was used.

## M5.2 | Offline recovery and isolation rehearsal

[Operations guide and recovery checksums](M52.md). Restored the 1,787
development inputs into two new workspaces on the same Windows host and
rebuilt each environment from the local package cache. The first reproduced
all 15 cutoffs and 50 robustness scenarios. The isolated rehearsal at
`runs/m52/isolated/runs/stage4-dry/ed38cebbc0bb4a3e92c2700dd87643db/`
matched all 48 published M5.1 payload hashes. Duplicate reservations, worker
termination and publication failures were exercised on synthetic inputs.
No registered evaluation, authorization, custody provisioning or gate change.
