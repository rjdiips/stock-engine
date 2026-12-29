# M5 defensive family · Stage 4 registration v1

Registered 2026-12-28. **Sealed. Zero of one family looks used.**
This registration does not authorize a data refresh, simulation, preliminary
score or paper trading. It covers EXP-004 and EXP-007 through EXP-012, all
22 additional signal variants and any equivalent reimplementation.

## Decision before opening

| Role | Frozen rule | Effect on the decision |
| --- | --- | --- |
| Primary · [EXP-012](../configs/experiments/exp-012.toml) | Retain through rank 15 and suppress resizing within two percentage points | Sole input to the family verdict |
| Comparison · [EXP-011](../configs/experiments/exp-011.toml) | Same retention and sizing, no band | Descriptive attribution only |

Both use ten slots, 126 daily returns, inverse-volatility weights capped at
15% without redistribution, and decisions every 21 sessions. No new variants,
averaging, retuning, reselection, parameter changes or fallback candidates.
EXP-007 stays retired. The 29-trial ledger is closed.

The registered hypothesis is that limiting replacements and small trades
preserves defensive performance after trading costs. In 2017–2021, EXP-012
returned 129.33% net and 127.70% at double costs, with 144 baseline fills.
EXP-011 returned 127.25% and 120.61%, with 472 fills. Their net Sharpes
were nearly identical. Both lagged TRI Sharpe in 2020 and 2021 and after
deep drawdowns. Neither proved superior Sharpe statistically (Holm p = 0.600).
EXP-012 also showed sensitivity to the cash reserve. Selection is final and
uses development evidence alone.

## One future evaluation

1. Require explicit authorization to open the family holdout **after** the
   complete 2022-01-01 through 2026-12-31 window is available. Use all NSE
   sessions in that interval. No partial years, alternate cutoffs, peeks,
   extensions or subsequent tests on later years. Stay sealed if incomplete.
2. Before any evaluation, verify the [lock](../configs/experiments/m5-holdout.json)
   and archived evidence. Archive the authorization, exact code, data vintage,
   checksums and immutable output destination. Validate the complete session
   calendar, unique marks, TRI alignment, security identities, rights and
   corporate actions without viewing strategy outcomes. Apply the registered
   historical conventions. Stop on unresolved material events, missing held
   prices, unreviewed held rights or unresolved accounting. Never silently
   drop an issuer or date. Any required implementation or data-mapping
   supplement must be documented before the look and reproduce development
   paths exactly. No change to signals, economic assumptions or gates.
3. Use a separate point-in-time extension with the unchanged 30-name,
   60-session turnover screen and five-rank buffer. Preserve the original
   development files. Start the engine in 2015 with ₹500,000 and 252 warm-up
   sessions. Require exact agreement with each archived development NAV,
   positions, order history and rights ledger through 2021. Carry the closing
   book, FIFO basis, claims, unsettled cash, trailing history, decision clock
   and legitimate pending orders across the boundary. No reset or end-of-2021
   forced liquidation. Only the evaluation horizon and input snapshot extend.
4. Run the two roles and gross, net and doubled-cost books together, independently,
   without interim results. Use the frozen fee schedule, 5 bp spread, 20 bp
   impact coefficient, 1% of prior 20-session ADV, 0.5% cash buffer, next-open
   execution, T+1 proceeds, whole-share bonus and reviewed rights policies.
   Scale fees, spread and impact together by 0/1/2. End at the final session
   close without synthetic liquidation. Use the last 2021 close of each book
   as its own denominator and include the first holdout return exactly once.
5. Reserve the single family look in a durable, append-only execution record
   before the first holdout simulation. Record the registration digest and
   run ID. A failed preflight before that boundary is blocked and unscored.
   A failure after reservation consumes the look. Preserve partial artifacts
   privately, mark the result invalid and stop promotion. No retry or role
   substitution. Validate and release both reports together, regardless of outcome.

## Binding rejection rule

The [Stage 4 gate](DESIGN.md#71-promotion-ladder) requires positive net
performance consistent with the walk-forward estimate. Use EXP-012's
pre-tax 1× path only. Apply all three comparisons at full precision.

| Required measure | Pass condition |
| --- | --- |
| Cumulative net return | Strictly greater than zero |
| Annualized daily net Sharpe | At least 0.16359428105527402 |
| Net Sharpe minus NIFTY 50 TRI Sharpe | At least −0.2388484593260103 |

Use aligned daily simple returns, zero cash yield and risk-free rate, sample
standard deviation and √252 annualization, exactly as in M5. The last two
floors are the lower endpoints of EXP-012's original 95% circular-block
bootstrap intervals. They define downside consistency, not prediction limits.
There is no upper rejection threshold. **A positive return can still fail.
A pass can include some index underperformance.** It does not establish alpha.

- Any missed condition rejects the entire family, even if EXP-011 succeeds.
  EXP-011 cannot rescue, veto or replace EXP-012.
- Missing, nonfinite or undefined required measures, a broken lock, data leakage
  or an unreconciled execution invalidate scoring. No advancement on invalid
  results. Distinguish invalidity from a valid economic failure in the ledger.
- Passing every condition on a valid evaluation permits consideration for
  Stage 5 only. No automatic paper or live deployment.

## Mandatory diagnostics, without extra gates

Publish each role's gross, net and 2× returns, TRI and annually reset
prior-two-year exposure mix, CAGR, volatility, Sharpe, drawdown and recovery,
annual and prior-close regime results, concentration, fills, turnover, fees,
cash, rejected orders, participation and rights audit. Report the primary
minus comparison differences. Repeat the M5 paired ten-session circular
bootstrap (10,000 draws, seed 42), including the primary one-sided test versus
TRI. Only the primary hypothesis is confirmatory. Label all comparison
statistics descriptive. No alternate benchmark or significance threshold
changes the verdict. Report limitations even on a pass.

## Verification while sealed

Run `uv run python -m quant.registration` to check the registration and frozen
text files. Add `--development` to verify the specified local development
artifacts. Neither command opens a market data store. Text hashes normalize
CRLF to LF. Archived binary hashes use exact bytes. The ordinary named
backtest path blocks this family from 2022 onward. These are local integrity
and accidental-use checks, not an external timestamp or a tamper-proof
authorization system. No holdout runner is enabled by this registration.
