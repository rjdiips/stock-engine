# Daily NSE delivery engine

From the repository root, after data sync, run

```powershell
uv run quant backtest configs/experiments/m2_demo.toml
```

This checks data quality, stops on failures, prints warnings, and creates a new directory under
`runs/`. Use `--data-dir` to select a store and `--output` to name a new directory. The Python
API works with synthetic stores too. Callers of the API are responsible for data validation.

The demo starts with ₹500,000, reserves 10% in target cash and assigns 30% each to three
stocks from today's snapshot. It exercises accounting, including a split. The selection
has survivorship bias. Results are pre-tax and carry open positions at their closing marks.
No liquidation or sale costs are invented at the end.

## Writing a strategy

```python
from quant.config import DEFAULT_DATA_DIR
from quant.data.store import ParquetStore
from quant.engine import BarContext, Settings, run_backtest

class Example:
    def on_bar(self, ctx: BarContext):
        if not ctx.is_rebalance_bar():
            return None
        if "INFY" in ctx.universe:
            return {"INFY": 0.25}
        return {}

result = run_backtest(
    ParquetStore(DEFAULT_DATA_DIR), Example(),
    Settings(capital=500000, warmup=20, rebalance_every=21),
    start="2025-01-01", end="2025-12-31",
)
print(result.daily[-1].nav)
```

- The engine calls the strategy once per close after warm-up. The first such close is a
  rebalance bar. The strategy decides whether to use that flag. The TOML basket uses it.
- `ctx.bar_date` is the session date. `ctx.universe` contains symbols with bars today.
  `ctx.history("INFY", "close", 20)` returns up to 20 total-return closes through that date.
  The history can include earlier stored sessions before the requested start. Volume uses
  split-adjusted shares. See [price units](DATA_NOTES.md#3-price-and-adjustment-conventions).
- `ctx.held` is a frozen set of symbols actually held at this close after fills.
  A former member can remain held until sold. Intersect holdings with the current
  eligible ranking before choosing incumbents. Each cost scenario has its own book.
- Return a complete target mapping. Omitted holdings target zero. An empty mapping means
  exit all, and `None` leaves holdings alone. Negative, nonfinite, unknown and leveraged
  targets are invalid. Weight caps clip individual targets without redistributing excess.
  Optional `rebalance_band` defaults to zero (disabled). A setting of 0.02 suppresses
  resizing a continuing holding within two percentage points of its target, measured
  against closing NAV before share rounding. It does not suppress entries, exits or
  reductions required by the engine's hard weight limit. No skipped amount is reallocated.
  Gross turnover caps proportionally scale the share changes at the decision close.
  Both constraints apply to planned trades. Gaps and partial fills can move realized weights.
- Orders expire after one open. At that open, the broker settles prior sales, applies
  splits to carried lots, pending quantities and trailing volumes, then credits dividends
  on carried shares in ex-date units. Dividends are available immediately by assumption.
  Missing marks for holdings stop the run. Fractional aggregate entitlements
  stop the run by default. EXP-004 through EXP-012 opt into `floor_bonus = true`
  for share increases. Round the aggregate award down, give fractional shares
  zero cash value and spread the whole shares proportionally across FIFO lots,
  preserving each lot's cost basis. Reverse splits retain the strict check.
  Demergers and rights require separate treatment.
- Sells execute first. New sale proceeds enter NAV immediately and become spendable next
  session. Buys use settled cash in alphabetical order after reserving the configured
  fraction of opening cash. The broker reduces unaffordable orders to whole shares.
- Participation uses the preceding `adv_days` sessions in the run, including warm-up.
  Until that window fills, orders receive `no_adv`. Set warm-up accordingly.
  Default adverse slippage in basis points is
  `spread_bps + impact_bps * sqrt(filled_shares / ADV)`. Both coefficients are assumptions.
  For sensitivity runs multiply both by two or three. The Python API accepts a custom
  `slippage(opening, side, qty, adv)` callable returning a positive Decimal execution
  price with nondecreasing total buy cost as quantity increases.
- Daily OHLCV cannot establish opening liquidity at a circuit. Supply known locked opens
  as `blocked = [{date = 2025-01-30, symbol = "INFY"}]` inside `[settings]` (illustrative),
  or pass a set of (pandas Timestamp, symbol) pairs via Python. There is no automatic band
  feed. Future session high, low, close and volume never determine fills.

## Charges and accounting

[Cost schedule](../configs/costs/nse_delivery.toml) uses the
[Zerodha delivery profile](https://zerodha.com/charges/) and
[NSE FA73061](https://nsearchives.nseindia.com/content/circulars/FA73061.pdf).
Common parameters can be overridden per period. Rates are fractions, DP is rupees including
GST once per sold symbol per day. The latest start date on or before the fill governs.
The pre-March 2026 exchange and IPFT rates are a proxy back to 2015. The remaining broker
and statutory assumptions are held fixed across both periods. For historical research,
replace proxy periods with verified schedules. The costs path is relative to the experiment.

Prices and fee components use Decimal half-up rounding to paise per fill. GST uses rounded
brokerage, exchange, IPFT and SEBI charges. Broker contract notes may aggregate and round
differently. For ₹100,000 of delivery turnover each way at the March 2026 rates, the
modeled buy costs ₹118.74 and the sale ₹119.08 including DP, or ₹237.82 combined before
slippage. Slippage is embedded in execution price. Never deduct it twice.

For benchmark data, tax scenarios and the additional HTML and CSV outputs, see [M3 reports](REPORTS.md).

## Auditing a run

| File | Contents |
| --- | --- |
| run.json | Settings, weights, cost periods, quality status and bias flag |
| orders.csv | Decision date, side, shares and trailing ADV before next-open adjustments |
| orders_rejected.csv | Unfilled amounts by cause, including partial orders and end of data |
| ledger.csv | Fills and dividends, individual charges, slippage and signed cash flows |
| splits.csv | Split ratios and quantities before and after each relevant split |
| fifo.csv | Matched lots with entry fees in basis and exit fees deducted from proceeds |
| daily.csv | Cash, unsettled proceeds, positions, NAV, exposure fraction, gross rupee turnover, fees and slippage |

For each close, initial capital plus cumulative signed cash flows equals cash plus unsettled
proceeds. Add marked holdings to obtain NAV. FIFO profit excludes dividends, which appear
separately in the ledger. Sale settlement transfers an existing receivable into cash.

## Rights replay

Pass `--rights` to a PIT backtest to apply the [M4 rights policy](RESEARCH_LOG.md#rights-replay-results--all-three-still-pass-in-m4).
Omitting the flag retains the original accounting for replication. The verified
snapshot and the original strategy settings are unchanged. The engine reads
the rights rows in `exceptions.csv` and reviewed terms in `engine/rights.py`.
It stops on an unreviewed held issue. Cached NSE BE quotes are checked by
session, ticker and ISIN. The replay manifest stores the offer terms and SHA-256
hashes of the four additional ZIPs under `data/raw/equities`.

Each scenario snapshots prior-close holdings before ex-date orders execute.
Whole claims are independent of subsequent parent trades. Nonspendable marked
claims appear in `daily.csv` as `rights_value`. They enter NAV and exposure
but never the equity ranking, tax lots or stock holdings. RE sales appear as
`rights_sale` in the net ledger. They use first-session volume for participation
and impact, next-open prices and the scenario's equity fee proxy. Unfillable
sales stop the run. RE sales count toward turnover, with proceeds unsettled
until the following session. Stock order counts exclude these automatic sales.
The equity tax estimate leaves rights proceeds untaxed.

`rights.csv`, `rights_gross.csv` and `rights_stress.csv` record each book's
claims. Pending rows use positive intrinsic value. Quoted rows use the first
traded close. Sold rows give proceeds net of fees and slippage. Lapse rows
record the ex-date decision to forgo subscription and any private sale.
Intrinsic estimates are diagnostics, not cash. Only sum the proceeds column
for receipts. The repeated daily quantity is an outstanding balance.
