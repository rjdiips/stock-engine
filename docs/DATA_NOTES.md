# Data notes — what is in `data/`, what we learned, and the caveats

_Last sync: 2026-12-28 (data through the 2026-12-24 session). Rebuild with `quant data sync`,
validate with `quant data check`; the full quality report is written to `reports/data_quality.md`
(gitignored)._

These notes describe the original, survivorship-biased M1 store. M4 verified
[14 additional exchange sessions](calendar_reconciliation.csv) and uses a
[separate reconciled calendar and execution store](UNIVERSE.md) for historical strategies.

## 1. What the snapshot contains

| Table | Rows | Notes |
| --- | ---: | --- |
| `bars` | 140,503 | 50 NIFTY 50 symbols, daily, 2015-01-01 .. 2026-12-24 |
| `index_bars` | 5,910 | NIFTY50 and NIFTY500 daily closes (2,955 sessions each) |
| `calendar` | 2,955 | trading sessions, 2015-01-01 .. 2026-12-24 |
| `corporate_actions` | 849 | 809 dividends + 40 splits (from Yahoo, split-adjusted values) |
| `instruments` | 50 | NIFTY 50 constituents as of 2026-12-28 (name, industry, ISIN, series) |
| `bhavcopy_bars` | 71,576 | official NSE EOD files for the last 20 sessions (38k+ scrips, raw prices + delivery) |

`data/` is gitignored and rebuildable. The sync manifest (`data/raw/sync_manifest.json`) records
config, package versions, row counts, filled/excluded dates and SHA-256 checksums of every table.

## 2. How the trading calendar is built (and why not from one series)

No single Yahoo series is reliable enough. While validating the first sync we found:

- **Yahoo's NIFTY 50 index (`^NSEI`) misses real sessions**: 2015-01-01, 2015-04-15,
  2016-01-01, 2016-08-12, 2018-01-01, 2019-01-01 and the two Muhurat sessions 2019-10-27 and
  2020-11-14. The bhavcopy archives confirm trading happened on the regular days.
- **Yahoo's stock bars contain a phantom session**: all 50 stocks have a bar on 2026-01-15, but
  that was an NSE holiday (Municipal Corporation Election – Maharashtra; official NSE holiday API
  and missing bhavcopy confirm). NSE's bhavcopy server returned the *previous day's* file for that
  date, so "HTTP 200" alone is not proof of a session — the file's own date must match.
- **Yahoo's NIFTY 500 index (`^CRSLDX`) misses 7 sessions** that NIFTY 50 and the stocks have
  (2021-01-01, 2022-12-26, 2024-01-01, 2024-02-19, 2025-01-01, the special Saturday Budget session
  2025-02-01, and 2026-01-01).

**Rule used** (`TradingCalendar.from_sources`, implemented in `quant.data.sync`): a date is a
session when it appears in **at least 2 of 3 independent sources** — NIFTY 50 bars, NIFTY 500
bars, stock bars.

- Excluded one-source dates (3): `2019-10-27` and `2020-11-14` (Muhurat trading, a one-hour
  evening/special session not present in either index series — immaterial for daily strategies and
  excluded in M1 and restored in the M4 calendar audit), and `2026-01-15` (phantom holiday bars).
- All remaining 2,955 dates are real sessions. Every session has bars for 100% of the symbols
  active at that time (`session_participation` check).

**Index gaps are filled from the official NSE archive** (`ind_close_all_DDMMYYYY.csv`, handled by
`quant.data.sources.nse_indices`) for any session an index misses:

| Index | Sessions filled from NSE archive |
| --- | --- |
| NIFTY50 | 2015-01-01, 2015-04-15, 2016-01-01, 2016-08-12, 2018-01-01, 2019-01-01 |
| NIFTY500 | 2021-01-01, 2022-12-26, 2024-01-01, 2024-02-19, 2025-01-01, 2025-02-01, 2026-01-01 |

Filled rows carry `source = "nse_ind_close_all"`. Old archive files use "CNX Nifty" / "CNX 500"
names and `DD/MM/YYYY` dates; the parser handles both and rejects stale files whose own date does
not match the requested session.

## 3. Price and adjustment conventions

**M1.1 contract for M2**

| Consumer | API | Units |
| --- | --- | --- |
| Broker, ledger, participation limits | `portal.bars(adjusted=False)` | OHLC and volume in the shares trading that day |
| Signals and returns | `portal.bars(adjusted=True)` or `portal.close_panel()` | Total-return OHLC and split-adjusted volume in the last visible share units |
| Ledger events | `portal.corporate_actions()` | Ex-date cash per share and new shares per old share |

Parquet stores Yahoo split-adjusted OHLCV and vendor `adj_close` for validation. The portal
multiplies stored OHLC and cash dividends by the product of splits strictly after their dates
and divides volume by it. This reverses vendor adjustments. A 2-for-1 split turns 10 shares
at ₹1,000 into 20 at ₹500. Apply the quantity change once. Both sides are worth ₹10,000.

For signals, the portal rebuilds `adj_close` in both views from visible dividends. Each
ex-date scales earlier prices by `1 - dividend / previous_close` in consistent split units.
The anchor is the last available bar per symbol through the earlier of `end` and `as_of`.
Requesting a shorter lookback with `start` preserves that anchor. Never book cash dividends
on a portfolio already valued using total-return prices.

Use an uncapped portal only for diagnostics. Capped portals restrict summaries and observed
sessions, reject current instrument metadata and cannot move forward. This guards against
accidental lookahead in the public API. It cannot recover original vendor vintages or remove
the static universe bias. Historical syncs fetch through today to undo later splits before
trimming to the requested end. Re-sync old truncated snapshots before using them for fills.

The quality report checks downloaded symbols against instruments, configured indices and
action counts against the sync manifest when available, and both sides of the NSE comparison
by symbol and session for the configured series. A missing requested archive session fails.
A deliberately skipped archive with no stored rows produces a warning.

- Yahoo's `Dividends` and `Stock Splits` columns are also split-adjusted (verified: RELIANCE's 2015
  dividend of 2.476525 reconciles exactly with the adjustment-factor jump after its later 1:1
  splits/bonuses).
- **Checks now passing:** 809 dividends reconcile with the `adj_close / close` factor jumps
  (0 mismatches); 40 splits checked (0 issues, 1 compared against bhavcopy overlap); 0 unexplained
  factor jumps; OHLC/volume sane in all tables.
- **Cross-check against official bhavcopy (last 20 sessions, 1,000 stock-days):** closes match
  exactly (median 0.0 bps difference, max 0.0 bps) and volumes match exactly (median 0.0%).
- **Indices are price indices** (no dividends). A total-return benchmark (NIFTY 50 TRI) is not yet
  in the store; that is an M3 item.

## 4. Reviewed large moves (`configs/data_events.toml`)

`quant data check` flags any stock-day moving more than ±35% in total-return terms. All three
flags in the current data were reviewed against exchange/news sources and annotated:

| Symbol | Date | Move | What it is |
| --- | --- | ---: | --- |
| ADANIENT | 2015-06-03 | −38.8% | Demerger of ports/power/transmission undertakings (Adani Transmission listed June 2015). Yahoo has no demerger adjustment. |
| TMPV | 2019-10-29 | +36.0% | Real Tata Motors rally. Bhavcopy closes: 126.85 (25-Oct) → 147.70 (27-Oct Muhurat session, excluded from our calendar) → 172.45 (29-Oct). |
| TMPV | 2025-10-14 | −40.2% | Tata Motors demerger record date (PV+JLR entity TMPV started ~₹400; shareholders also got CV shares). |

## 5. Known limitations and caveats (read before backtesting)

1. **The universe is survivorship-biased.** `configs/universes/nifty50_2026-12-28.csv` is the
   NIFTY 50 list *as of 2026-12-28* applied backwards. That is deliberate for M1 (fast, liquid
   pipeline bring-up) and is replaced by a point-in-time universe built from bhavcopy history in M4.
2. **TMPV's early history is not the PV company.** Yahoo maps `TMPV` to the pre-2025-10-14 combined
   Tata Motors series (and present-day `TATAMOTORS` is the listed CV entity). Pre-demerger TMPV
   bars are the old combined company; demerger value in other listed entities is not adjusted.
   Treat TMPV pre-2025-10-14 with care (exclude or annotate) in strategies.
3. **Demergers/spin-offs are not adjusted by Yahoo** in general. The large-moves check catches the
   big ones (>35%) and `configs/data_events.toml` documents reviewed events; smaller demerger
   effects can go unnoticed.
4. **Seven symbols start after 2015-01-01** because they listed later: BSE (2017-02-03),
   ETERNAL (2021-07-23; Yahoo carries the renamed Zomato history), HDFCLIFE (2017-11-17),
   INDIGO (2015-11-10), JIOFIN (2023-08-21), MAXHEALTH (2020-08-21), SBILIFE (2017-10-03).
5. **Bhavcopy history is only the last 20 sessions** by default (for official cross-checking).
   A full backfill (2020+ full files; the older legacy format before that) is a slow,
   rate-limited job intended for the M4 point-in-time universe work. Do not hammer the NSE
   archive.
6. **Yahoo is a best-effort source.** It can change, rate-limit or silently revise data. That is
   why every sync is checked against bhavcopy and the quality suite must stay green before results
   are trusted.
7. **Data freshness.** Syncs only keep sessions whose bar is complete (cut-off 16:00 IST); run
   `quant data sync` to refresh. A sync re-downloads Yahoo history and reuses already-stored
   bhavcopy sessions.
8. **Muhurat sessions are excluded from the calendar** (they are one-hour special sessions absent
   from index series). Returns that span the Diwali gap therefore show the combined move, which is
   what triggered the TMPV 2019-10-29 review above.
