# stock-market

Personal research lab for testing systematic trading strategies on Indian equities (NSE).

**New here? Start with [`docs/DESIGN.md`](docs/DESIGN.md).** It explains what we are building, the
rules of the game, and the roadmap from empty repo to a paper-traded strategy. Keep
[`docs/GLOSSARY.md`](docs/GLOSSARY.md) open next to it — every term is explained there in plain
English.

## Progress

- [x] **M0** — Design doc and repo skeleton
- [ ] **M1** — Data foundation (download, store, check NSE daily data)
- [ ] **M2** — Backtest engine, Indian cost model, portfolio accounting
- [ ] **M3** — Metrics, reports, buy-and-hold benchmark
- [ ] **M4** — First strategies and point-in-time universe
- [ ] **M5** — Walk-forward testing and significance
- [ ] **M6+** — Intraday, F&O shorting, paper trading (only if justified)

## Repository map

| Path                  | What lives there                                                |
| --------------------- | --------------------------------------------------------------- |
| `docs/DESIGN.md`      | The design document (architecture, costs, research protocol)    |
| `docs/GLOSSARY.md`    | Plain-English definitions of every term used in this repo       |
| `docs/RESEARCH_LOG.md`| Every experiment: hypothesis → config → result → verdict        |
| `src/quant/`          | Library code: data, engine, strategies, metrics, evaluation      |
| `configs/`            | Cost tables, universes, experiment configs (TOML)                |
| `tests/`              | Automated checks that the engine and data behave honestly        |
| `notebooks/`          | Scratch exploration (never imported by library code)             |
| `data/`, `runs/`, `reports/` | Local outputs, not committed to git                      |

## Ground rules

1. A backtest is a *falsification* tool, not a money printer.
2. No trade without realistic costs and slippage.
3. Signals from bar `t` can only trade from bar `t+1` onward.
4. Every experiment gets a research-log entry — including the failures.
5. Nothing goes live until it survives walk-forward, a holdout window, and paper trading.

> Educational research project only. Nothing here is financial advice. Markets can and do lose
> money; never trade capital you cannot afford to lose.
