# Stage 4 runner · sealed development rehearsal

The [registered protocol](HOLDOUT.md) and [registration](../configs/experiments/m5-holdout.json)
remain authoritative. Only the development rehearsal is enabled. No real
release, extended snapshot or family reservation is supplied by this feature.

For a rehearsal with an archived vintage and simulated approval, follow the
[data vintage and release workflow](STAGE4_RELEASE.md). The optional
`--release-id` binds a development replay to the verified case before reservation.

The [M5.1 supplement](M51.md) validates seven annual action files and checks
the exact session set. It runs all six books through the development anchor in
temporary storage before reservation. A mismatch stops the workflow there.
After reservation the full runs repeat those checks and independently reconcile
fees, FIFO basis, rights and settlement using the verified in-memory inputs.

## Rehearsal

From the repository root with the original local development artifacts present, run

```powershell
uv run python -m quant.registration --development
uv run python -m quant.stage4 --dry-run
```

No network access, data refresh, custom dates, custom candidate selection or
config overrides are needed. This uses the original 2015–2021 PIT store,
frozen fee and experiment files, four development rights ZIPs and the
registered development evidence. The TRI reader consumes exactly the calendar's
1,734 development rows after the header. It skips the combined calendar audit,
later-year benchmark cross-check and whole-file TRI hash. Instead it records
the TRI prefix hash, verifies dates and reconciles scored levels with both
locked benchmark paths. Equity tables, rosters, exceptions and rights archives
are verified against frozen inputs.

The engine starts in 2015 with the registered capital and 252-session warm-up.
The rehearsal uses the last 2016 close as a surrogate anchor and January 2017
through December 2021 as the five-year evaluation slice. It includes the first
return once, with no reset, and uses a separate denominator for each book.
The annual cash mix uses each strategy's preceding two calendar years of scored
exposure with daily costless rebalancing. The first weight therefore uses available scored 2016 observations.
The six simulations are independent. There is no terminal liquidation.

## Evidence and failure handling

Every rehearsal uses a fresh `runs/stage4-dry/<run-id>/` location. The
reservation and report explicitly identify development mode. Its classification
is illustrative because the data were used to select the family and thresholds.

- `inputs/` contains code and frozen text copies. `reserved.json` records the
  authorization scope, run ID, digest, output destination, versions and data
  fingerprints. A rehearsal does not update any family ledger.
- Each book exports its daily state, ledger, FIFO disposals, orders, rejections,
  splits and rights claims. All six NAV series and rights schedules must match
  the archived development portion. The original net books also have archived
  positions, cash, transactions, FIFO, orders, rejections and splits, checked
  row for row. A separate reconciliation tracks quantities, prior-close
  exceptions, cash settlement, outstanding claims and marked NAV each day.
- Before publication the rehearsal must reproduce archived M5 metrics and
  bootstrap results within 1e−10. Only EXP-012 enters the frozen classifier.
  EXP-011 is descriptive. Annual and regime diagnostics use the registered
  M5 conventions. The participation diagnostic uses executed equity shares
  divided by the order's split-adjusted prior ADV. RE sales appear separately.
- `results/report.html` and `results/summary.json` present the pair. Each role
  has `paths.csv`, `returns.csv` and three book directories. `completed.json`
  hashes the published files. No individual strategy report is released early.
- Failed preflight does not reserve a look. Reservation uses exclusive file
  creation and a flushed record. A caught failure after reservation produces
  `invalid.json` and leaves staging under `.private/`. A crash may leave only
  a reservation. Either state blocks reuse. The staging directory is renamed
  once for publication. These are local filesystem controls, not an external
  append-only service. Protect the workspace with host permissions.

## Registered mode remains blocked

The [M5.2 custody rules](M52.md#failure-and-custody-rules) require a durable
external reservation before the local receipt and simulation. A missing
external publication receipt requires manual review. Never retry a reserved run.

The registered branch has a single family destination independent of run ID,
`runs/stage4/<registration-id>/`. Its admission check runs before opening an
extension. The runner has no trusted access or release digest. A clock change, a CLI
flag or an unapproved JSON file cannot authorize it. The ordinary strategy
guard remains in place.

After complete data availability and separate explicit authorization, the
release workflow requires the exact authorization, date, original
registration digest, full registered window, data vintage, reviewed calendar
and corporate actions, PIT manifest hash, calendar hash, TRI prefix hash and
rights ZIP hashes. It must pin the approved release digest separately without
weakening the original lock. No such supplement has been activated. The future
extension must be separate from the development data. Unresolved material
events, missing marks, unreviewed held rights or differences in the development
prefix block advancement. A reserved registered attempt consumes the family's
one look even if it fails. No retries, substitute candidate or automatic
promotion are permitted.
