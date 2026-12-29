# Historical NSE universe · M4

The original stock snapshot and basket reports stay reproducible. Historical experiments
use a separate store under `data/pit_dev`. If it already exists, run only the backtests.
To rebuild from a fresh checkout, complete the README data sync and TRI download first.

```powershell
uv run quant data pit --start 2018-01-01 --end 2019-12-31 --output data/pit_dev
uv run quant backtest configs/experiments/exp-001.toml
uv run quant backtest configs/experiments/exp-002.toml
uv run quant backtest configs/experiments/exp-003.toml
```

The first build downloads one cash-market ZIP per session, validates dates and caches
files under `data/raw/equities`. Two annual NSE corporate-action responses supply
dividends, splits and bonuses. A failed archive download can be resumed by rerunning
the command. An existing output directory is never replaced. Use another destination
and set the experiment's `universe` to that directory's name for a new snapshot.
Run outputs use fresh directories. The [research log](RESEARCH_LOG.md) records the rules,
scope, limitations and verdicts.

### Momentum extension

For EXP-002, build two snapshots from the same cache. The 2015 start adds earlier
development years. The 2018 start preserves the original rebalance dates for the
continuation check. Each run warms up for 252 sessions and carries positions across
year boundaries. Skip builds for existing snapshots and use fresh run directories
when replaying.

```powershell
uv run quant data pit --start 2015-01-01 --end 2021-12-31 --output data/pit_2015_2021
uv run quant data pit --start 2018-01-01 --end 2021-12-31 --output data/pit_2018_2021
uv run quant backtest configs/experiments/exp-002-extended.toml --output runs/momentum-extended
uv run quant backtest configs/experiments/exp-002-forward.toml --output runs/momentum-forward
```

For annual returns divide each December closing NAV by the prior December close,
using starting capital for the first year. For the continuation use the final 2019
close as the base. The blend uses each run's full-period mean exposure throughout,
including for annual comparisons.

## Exchange calendar

The M1 calendar had 2,955 trading days. The official NIFTY 50 TRI had 14 additional
dates, each confirmed by a matching dated equity ZIP with positive EQ activity.
The [audit list](calendar_reconciliation.csv) links each original archive and counts
active EQ rows. The M4 audit covers all 2,969 dates. The executable 2018–2019 panel
uses 491 sessions, including 2019-02-13, 2019-03-29 and 2019-10-27. No missing
prices were interpolated. Special sessions count as one observation for rolling windows.
The audit cannot detect a date missing from both the TRI and M1 sources.

## Who can enter at each close

1. Read all series and retain exchange symbols and ISINs. Only EQ rows with an INE
   issuer identifier, positive volume and positive finite rupee turnover qualify.
   Record the series and trade-to-trade flag for audit. The pool included 1,704
   distinct eligible symbols across 935,700 source rows.
2. Require 60 consecutive eligible trading sessions through the decision close.
   A gap resets eligibility. Rank by median turnover, breaking ties by symbol.
   The issuer prefix plus ticker identifies a history. A rename starts a new
   liquidity history. An ambiguous reused ticker blocks the execution build.
3. Keep previous members ranked 35 or better, then fill remaining slots by rank.
   Membership changes only at the close. The 432 eligible sessions all had 30
   names. There were 57 distinct members, 28 outside the M1 snapshot.
4. Materialize execution history for the union of those names after ranking.
   This keeps historical data for exiting positions. Strategies receive only
   current members for selection, and orders execute from the next open.
   Existing holdings can be sold after leaving the universe. BE and BZ may supply
   delivery marks and exits. A missing held mark stops the run.
5. The strategy evaluates its rule on scheduled closes. Names leaving between
   rebalances are reviewed at the next scheduled rebalance. Long-only delivery
   restrictions apply. This dataset does not include full historical ASM/GSM,
   F&O ban lists, opening order queues or intraday circuit data.

## Audit and assumptions

- `calendar_audit.csv` records all sessions and highlights additions.
- `membership.parquet` contains the observed rows, eligibility, median, rank,
  series flags and final membership. Absence means no eligibility for that session.
- `pit.json` records parameters, coverage and checksums. The CLI verifies the snapshot
  before each experiment. Access a historical roster via
  `DataPortal(PITStore("data/pit_dev"), "2019-01-09").universe()`.
- `exceptions.csv` lists six rights or arrangement notices. The pipeline maps issuer
  actions by ex-date and ISIN prefix to handle renamed symbols. Published history can
  be revised. Dividends on a simultaneous bonus date are interpreted in pre-bonus units.
  The development panel has 132 dividends and six splits or bonuses. The builder
  checks reconstructed OHLC and volume against the original 27,987 execution rows.
- `--size`, `--lookback` and `--buffer` allow other panel builds. Registered M4
  strategies enforce the 30/60/5 settings. Other windows need their own review of
  corporate actions, ticker changes, delistings and suspensions. Today's snapshot
  does not determine historical eligibility. This does not eliminate every data bias.
