# Glossary

Plain-English definitions of every term used in this repo. No finance background assumed.
Entries are grouped roughly in the order you'll meet them as we build, so you can read top to
bottom once and then use it as a lookup table.

---

## 1. Market data and prices

- **Bar (OHLCV)** — One row of price history: **O**pen (first trade of the period), **H**igh,
  **L**ow, **C**lose (last trade), **V**olume (shares traded). One bar per day for daily
  strategies, one per minute for intraday. Everything we backtest starts as bars.
- **Timeframe** — How much time one bar covers: daily, weekly, hourly, 5-minute. Our engine is
  *timeframe-agnostic* (same code works for any bar size); we start with daily.
- **Ticker / symbol** — Short code for a security: `RELIANCE` on NSE, written `RELIANCE.NS` on
  Yahoo Finance. Our internal symbols are plain NSE symbols.
- **Corporate action** — An event that changes a company's share count or pays cash to holders:
  splits, bonuses, dividends, rights issues. Raw prices move mechanically on the ex-date, so we
  must adjust for these or the backtest sees fake crashes and fake returns.
- **Split / bonus issue** — The company multiplies the number of shares (e.g. 1 share becomes 2
  on a 1:1 bonus), so each share's price halves. The holder's total value is unchanged, but an
  unadjusted price chart shows a 50% "crash".
- **Dividend** — Cash paid per share. The price drops roughly by the dividend on the ex-date;
  total return counts the cash, price return doesn't.
- **Ex-date** — The date from which a buyer is *not* entitled to the corporate action; prices
  adjust on this date.
- **Raw vs adjusted price** — *Raw* price is what actually traded (used for fills, cash and
  charges). *Adjusted* price rewrites history as if splits/bonuses/dividends never caused jumps
  (used for signals and returns). Never mix the two.
- **Total Return Index (TRI)** — An index variant that assumes dividends are reinvested. A price
  index (like the headline NIFTY 50) ignores dividends, so over long periods the TRI is
  meaningfully higher. Our benchmark is the NIFTY 50 TRI.
- **NIFTY 50 / NIFTY 500** — NSE's flagship indices: 50 largest / 500 largest listed companies.
  "The market" for our purposes is usually the NIFTY 50.
- **ETF (exchange-traded fund)** — A fund that trades on the exchange like a stock. NIFTYBEES
  tracks the NIFTY 50, so it's a practical way to "buy the index" — an index itself is just a
  number and can't be traded.
- **Bhavcopy** — NSE's official end-of-day data file: prices, volume, turnover and delivery
  percentage for every listed scrip each day. Free, authoritative, and includes stocks that later
  delisted.
- **Point-in-time (PIT)** — "As it was known on that date." A point-in-time universe is the list
  of stocks actually eligible on each historical date — not today's list projected backwards. Our
  data portal only lets strategies see point-in-time data.

## 2. How the Indian market works (NSE)

- **NSE / BSE** — India's two main stock exchanges (National Stock Exchange, Bombay Stock
  Exchange). We use NSE.
- **Cash segment** — Normal buying and selling of shares with full payment. No leverage. Our
  first strategies trade here.
- **F&O (futures & options)** — Derivatives whose value comes from an underlying stock or index.
  Futures let you *short* (bet on falling prices), but require margin. Out of scope for now.
- **Long / short** — Long = owning a stock, profiting if it rises. Short = betting against it,
  profiting if it falls. Cash segment allows holding longs overnight; overnight shorts need F&O.
- **Delivery vs intraday** — *Delivery*: you buy, take shares into your demat account, and hold
  at least overnight (full STT, DP charges on selling). *Intraday*: buy and sell the same day and
  must square off before the close (lower STT, no DP charges, different brokerage). Our first
  strategies are delivery.
- **T+1 settlement** — Trades settle the next trading day: shares and cash actually change hands
  then. In our simulator, sale proceeds become usable the next day (no same-day cash recycling).
- **Circuit limits / price bands** — The maximum a stock is allowed to move in a day
  (2%, 5%, 10% or 20% depending on the stock; dynamic bands for F&O stocks). If a stock is locked
  at its limit, you may not be able to buy or sell at all.
- **T2T / BE series** — Trade-to-trade stocks: delivery only, no intraday netting. An intraday
  strategy cannot trade these.
- **ASM / GSM** — NSE surveillance lists for stocks with unusual price moves; they come with
  extra margins and restrictions. Strategies should skip these names.
- **F&O ban list** — Stocks whose futures and options are temporarily restricted when open
  interest crosses limits. Matters once we add shorting via F&O.
- **Liquidity / ADV** — How easily a stock trades without moving its price. **ADV** = average
  daily volume (in shares or ₹ turnover). Big, actively traded stocks are "liquid".
- **Participation rate / market impact** — Your order size as a share of the stock's daily
  volume. 0.1% of ADV is invisible; 10% pushes the price against you. We cap orders at a small
  share of ADV (e.g. 1–5%).
- **Bid–ask spread** — The gap between the best available buy (bid) and sell (ask) price. Market
  orders pay it, which is one source of slippage.
- **Slippage** — The difference between the price you expected and the price you actually got.
  Buying nudges the price up a little, selling nudges it down. Measured in *basis points*
  (bps): 100 bps = 1%. Our engine always charges some.
- **Next-open execution** — We decide using today's close (15:30) and trade at tomorrow's open
  (09:15). That's the earliest a real trader could act on a close-based signal; filling at the
  same close would be cheating.
- **Broker / discount broker** — A firm that places your orders on the exchange (Zerodha, Upstox,
  etc.) and charges brokerage. Discount brokers keep fees flat and low.
- **Paper trading (shadow run)** — Running the strategy's signals on live market data with no
  real money, and comparing the outcome with the backtest. The last step before real capital.

## 3. Costs and taxes (India)

- **Brokerage** — Your broker's fee per trade. Many discount brokers charge ₹0 for equity
  delivery and up to ₹20 or a small percentage per intraday order.
- **STT (Securities Transaction Tax)** — Tax on every trade. Delivery: 0.1% on buy **and** 0.1%
  on sell. Intraday: 0.025% on the sell side only. The single biggest statutory cost for delivery
  trading.
- **Exchange transaction charges** — Fee charged by NSE for running the exchange: about 0.003% of
  turnover, both sides. Revised from time to time.
- **SEBI turnover fee** — Regulator's fee: ₹10 per crore of turnover (0.0001%), both sides.
- **Stamp duty** — Tax charged only on buys: 0.015% for delivery, 0.003% for intraday.
- **GST** — 18% on (brokerage + exchange transaction charges + SEBI fee).
- **DP charges** — Depository fee when you sell shares from your demat account: roughly ₹13–25 +
  GST per scrip per day (varies by broker). Flat per scrip, so it hurts small orders
  proportionally more.
- **Round trip** — Buying and later selling the same position. On NSE delivery, a ₹1,00,000 round
  trip costs roughly ₹225–250 (**≈0.22–0.25%**) before slippage.
- **Cost drag** — The part of a strategy's gross return eaten by costs and slippage. E.g. 0.25%
  per round trip × 10 full-portfolio round trips a year ≈ 2.4% of NAV lost per year.
- **STCG (Short-Term Capital Gains tax)** — Tax on gains from shares held 12 months or less:
  20% (plus cess/surcharge), as of FY 2025-26.
- **LTCG (Long-Term Capital Gains tax)** — Tax on gains from shares held more than 12 months:
  12.5% on gains above ₹1.25 lakh per financial year.
- **Financial year (FY)** — 1 April to 31 March; the period over which India computes capital
  gains tax.
- **FIFO (First-In, First-Out)** — When you sell, the earliest-purchased shares are treated as
  the ones sold. We track purchase lots this way so the tax layer can tell whether each sale is
  short-term or long-term.

## 4. Backtesting and its traps

- **Strategy** — A rule that decides what to hold, e.g. "hold NIFTYBEES while NIFTY 50 is above
  its 200-day average, otherwise hold cash." In code: takes history, returns target weights.
- **Signal** — The raw trigger a strategy computes (e.g. "momentum score is positive"). It only
  becomes an order after sizing and risk constraints.
- **Target weights** — The portfolio a strategy wants, written as fractions of NAV (e.g.
  `RELIANCE: 0.08, INFY: 0.06, ...`); whatever is left is cash. The engine converts weights into
  whole-share orders.
- **Universe** — The set of stocks a strategy may pick from on a given date. Using today's index
  members for historical dates creates survivorship bias.
- **Rebalance** — Updating holdings to match new target weights (e.g. every month-end). Each
  rebalance creates trades and costs.
- **Backtest** — Replaying history through a strategy and the simulator to get a hypothetical
  track record for it.
- **Benchmark** — The fair comparison for a strategy, usually buy-and-hold NIFTY 50 TRI. If a
  strategy can't beat its benchmark after costs, it isn't adding anything.
- **Buy-and-hold** — Buy at the start and never trade. The benchmark strategy.
- **Warm-up period** — Early bars skipped so indicators (like a 200-day average) have enough
  history. Not counted in performance.
- **Look-ahead bias** — Accidentally using information that wasn't available at the time. The
  classic cheat; even subtle versions (e.g. using a figure revised later) inflate results.
- **Survivorship bias** — Testing only on stocks that exist today, because the failures
  disappeared from your data. Today's NIFTY 50 contains only survivors.
- **Overfitting** — Tuning a strategy until it fits the past beautifully, so it captures noise
  instead of a repeatable edge. Shows up as great backtests that fail out-of-sample.
- **Data snooping / multiple testing** — Testing many variants and reporting only the best.
  Pure noise eventually produces a "great" strategy if you try enough variants; we count every
  trial in a strategy family.
- **Regime luck** — A result that comes from one market environment (only the 2021 bull run, or
  only a crash year). We break results down by regime to expose it.
- **In-sample vs out-of-sample (IS / OOS)** — In-sample history is used to design and tune;
  out-of-sample history is untouched and used to judge. Only OOS results count as evidence.
- **Walk-forward testing** — Rolling procedure: pick parameters on a training window, trade the
  next unseen window, roll both forward, repeat. The concatenated OOS pieces form the honest
  track record.
- **Holdout period** — A final slice of history (e.g. the last 4 years) sealed away and looked
  at only once per strategy family, after everything else has passed.
- **Parameter plateau** — When slightly different parameter values give similarly good results.
  A plateau is more likely a real effect than a lone peak that vanishes when you nudge a number.
- **Robustness / stress tests** — Re-running a strategy under harsher assumptions: 2–3× costs,
  more slippage, capped trade sizes, different sub-periods. If it only survives kind assumptions,
  it doesn't survive.
- **Pre-registration / research log** — Writing down the hypothesis, parameters and success
  criteria *before* seeing results, and recording every experiment — including failures — in
  `docs/RESEARCH_LOG.md`.
- **No-lookahead test (future-mutation test)** — An automated test that changes future prices and
  checks that past positions and fills stay identical.

## 5. Measuring performance

- **Equity curve** — Chart of portfolio value over time; the fundamental output of a backtest.
- **NAV (Net Asset Value)** — Total portfolio value = cash + market value of holdings. We start
  at e.g. ₹10,00,000 and watch how it changes.
- **Return** — Percentage change in NAV over a period.
- **CAGR (Compound Annual Growth Rate)** — The steady yearly rate that would take the starting
  NAV to the ending NAV. "12% CAGR" means 12% per year, compounded.
- **Volatility** — Annualised standard deviation of returns; how much the NAV bounces around.
- **Drawdown / max drawdown** — Fall from the highest previous NAV. *Max drawdown* is the worst
  such fall: the biggest pain you would have had to sit through.
- **Time underwater** — How long it takes after a peak to get back to that peak.
- **Risk-free rate** — Return on a practically riskless asset (in India, often the 91-day
  government Treasury bill yield). The baseline that risky strategies must beat.
- **Sharpe ratio** — (CAGR − risk-free rate) ÷ volatility. Return per unit of wobble; higher is
  better. Smooth strategies score higher than bumpy ones with the same return.
- **Sortino ratio** — Like Sharpe, but only downside moves count as risk; upside volatility
  isn't punished.
- **Calmar ratio** — CAGR ÷ |max drawdown|. Return per unit of worst-case pain.
- **Beta** — How much the strategy moves with the benchmark: 1 = one-for-one, 0.5 = half as much.
- **Alpha** — Return left over after accounting for market exposure (beta). We want alpha, not
  disguised beta.
- **Information ratio** — Excess return over the benchmark ÷ how erratic that excess return is
  (tracking error). Measures consistency at beating the benchmark.
- **Exposure** — Fraction of NAV actually invested in stocks (the rest is cash). A strategy with
  60% average exposure should be compared with a 60% benchmark / 40% cash blend too.
- **Turnover** — How much the portfolio trades, expressed as a multiple of NAV per year. 200% =
  traded twice the portfolio's value over the year. More turnover, more cost drag.
- **Hit rate (win rate)** — Percentage of trades that made money.
- **Payoff ratio** — Average profit on winning trades ÷ average loss on losing trades.
- **Bootstrap confidence interval** — A way to estimate luck: repeatedly resample the strategy's
  return history in blocks and recompute the metric. The resulting range tells you how much the
  result could be chance; if it includes zero, you can't yet claim an edge.
- **Deflated Sharpe ratio** — A Sharpe ratio adjusted for how many variants you tried. Try 500
  variations and one will look great by luck; the deflated version discounts that.
- **Capacity** — How much money a strategy can absorb before its own trades move prices against
  it or hit the participation cap.

## 6. Project tooling words

- **uv** — The tool that manages this project's Python version and packages (roughly Python's
  equivalent of npm). It pins Python 3.12/3.13 and builds a reproducible environment from
  `pyproject.toml` + `uv.lock`.
- **Parquet** — A compact, fast, column-oriented data file format where we store price history.
  Like CSV, but far smaller and faster.
- **TOML** — A simple config format (`key = value`). Used for cost tables, universes and
  experiment configs.
- **Run manifest** — A JSON snapshot stored with every backtest recording exactly what ran:
  config, data snapshot, code commit, timestamps, seeds. Lets any result be reproduced.
- **Tearsheet** — A one-page report card for a strategy: metrics table + charts (equity curve,
  drawdown, monthly returns, exposure).
- **QuantStats** — An open-source Python library that produces a standard HTML tearsheet from a
  daily-returns series. We use it as an optional reporting layer on top of our own metrics.
