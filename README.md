# stock-market

Personal research lab for testing systematic trading strategies on Indian equities (NSE).

**New here? Start with [`docs/DESIGN.md`](docs/DESIGN.md).** It explains what we are building, the
rules of the game, and the roadmap from empty repo to a paper-traded strategy. Keep
[`docs/GLOSSARY.md`](docs/GLOSSARY.md) open next to it — every term is explained there in plain
English.

## Progress

- [x] **M0** — Design doc and repo skeleton
- [x] **M1** — Data foundation (download, store, validate NSE daily data) — see
  [`docs/DATA_NOTES.md`](docs/DATA_NOTES.md) for what the data contains and its caveats
- [x] **M1.1** — Universe and archive coverage, historical execution prices, capped strategy access
- [x] **M2** — [Daily delivery engine, Indian cost model and FIFO accounting](docs/ENGINE.md)
- [x] **M3** — [Metrics, offline reports, NIFTY 50 TRI and estimated capital gains tax](docs/REPORTS.md)
- [x] **M4** — [Historical universe and calendar](docs/UNIVERSE.md), [twelve development screens](docs/RESEARCH_LOG.md)
- [x] **M5** — [Development walk-forward tests and significance](docs/REPORTS.md#m5-walk-forward-evaluation) · [Stage 4 registration sealed](docs/HOLDOUT.md) · [Development rehearsal](docs/STAGE4_RUNNER.md) | [Data vintage and release review](docs/STAGE4_RELEASE.md)
- [ ] **M6+** — Intraday, F&O shorting, paper trading, alt data (only if justified)

## Quick start

Requires [`uv`](https://docs.astral.sh/uv/); Python 3.12 is pinned in `.python-version`.

```powershell
uv sync                    # create the environment and install dependencies
uv run quant data sync     # download NSE data into data/ (gitignored, ~1 minute)
uv run quant data check    # run 10 data-quality checks -> reports/data_quality.md
uv run quant data info     # show what is stored
uv run quant data tri      # verify and cache official NIFTY 50 total-return levels
uv run quant backtest configs/experiments/m2_demo.toml  # static basket smoke test → runs/
uv run pytest              # offline test suite (no network needed)
```

The first sync pulls ~12 years of daily bars for the 50 NIFTY 50 stocks, two indices, corporate
actions, and the last 20 official NSE bhavcopy files for cross-checking. `data/` and `reports/`
are local and rebuildable; the test suite uses synthetic fixtures only.

For M4, follow the [historical universe guide](docs/UNIVERSE.md). It builds a separate
execution store from NSE archives. Existing M2 and M3 baskets keep their original calendar.

## Repository map

| Path                                | What lives there                                                |
| ----------------------------------- | --------------------------------------------------------------- |
| `docs/DESIGN.md`                    | The design document (architecture, costs, research protocol)    |
| `docs/GLOSSARY.md`                  | Plain-English definitions of every term used in this repo       |
| `docs/DATA_NOTES.md`                | What the synced data contains, how it was validated, caveats    |
| `docs/RESEARCH_LOG.md`              | Every experiment: hypothesis → config → result → verdict (M4+)  |
| `docs/research/losingloonies.md`    | Research note on the LosingLoonies channel: ideas to reuse      |
| `docs/research/losingloonies-code.md` | Code-level teardown of his backtests + replication blueprint   |
| `configs/data.toml`                 | Data sync settings (universe, history start, indices, bhavcopy) |
| `configs/universes/`                | Committed index-constituent snapshots                           |
| `configs/data_events.toml`          | Human-reviewed large price moves (demergers etc.)               |
| `configs/costs/`                    | Effective-dated delivery fee assumptions                                         |
| `src/quant/`                        | Library code: data, engine, strategies, metrics, evaluation     |
| `tests/`                            | Offline tests for data, execution, reporting and strategies        |
| `notebooks/`                        | Scratch exploration (never imported by library code)            |
| `data/`, `reports/`, `runs/`        | Local outputs, not committed to git                             |

## Ground rules

1. A backtest is a *falsification* tool, not a money printer.
2. No trade without realistic costs and slippage.
3. Signals from bar `t` can only trade from bar `t+1` onward.
4. Every experiment gets a research-log entry — including the failures.
5. Nothing goes live until it survives walk-forward, a holdout window, and paper trading.

> Educational research project only. Nothing here is financial advice. Markets can and do lose
> money; never trade capital you cannot afford to lose.
