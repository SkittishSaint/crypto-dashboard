# Futures bot design and strategy rules

## Existing application and upgrade

The original project was a small Python/Flask dashboard. `app.py` fetched
CoinGecko spot-price arrays for a fixed list of assets, converted them to a
one-column pandas frame, and displayed heuristic pattern labels. The pattern
module used price-only swing points and had no OHLCV backtest or execution
integration. The project had no frontend build system or existing test suite.

The bot is now the application entry point through `app.py`; `python bot_app.py`
remains available as a direct equivalent. Its modules are:

* `trading/config.py`: `.env` loading, validation, safe defaults, and live-mode
  opt-ins.
* `trading/binance.py`: USDⓈ-M Futures REST client, signed requests, retries,
  exchange filters, isolated leverage setup, and protected market entry.
* `trading/patterns.py`: closed-candle setup detection, forward outcome labels,
  and Wilson reliability scoring.
* `trading/engine.py`: scanning, qualification, position caps, paper execution,
  account reconciliation, and structured operational logging.
* `trading/storage.py`: SQLite history of matches and trades.
* `bot_app.py` and `templates/trading_dashboard.html`: read-only status,
  active-trade, qualification, and match views.

The loop polls the Binance Futures kline REST endpoint; it does not rely on
WebSocket connectivity. Use the Binance USDⓈ-M Futures Testnet by setting
`BINANCE_TESTNET=true`. `DRY_RUN=true` (the default) submits no orders and
simulates positions against public candles. To test actual order placement,
set `DRY_RUN=false` while keeping `BINANCE_TESTNET=true` and provide Testnet
credentials. Live mainnet orders additionally require
`ALLOW_LIVE_TRADING=true`.
The service is designed to run as one bot process; do not run multiple bot
workers against the same account/database.
The engine also refuses to simulate or reconcile persisted open positions
under a different execution mode, preventing a switch between dry-run,
Testnet, and live from silently taking ownership of the wrong positions.

## Exact historical rules

Each setup is detected using only completed OHLCV candles:

* `bullish_engulfing`: previous candle is red, current candle green, and the
  current real body contains the previous real body.
* `breakout_20`: current close exceeds the maximum high of the preceding 20
  candles, and current volume exceeds the median volume of those same 20
  preceding candles.
* `ema_cross_9_21`: EMA(9) crosses above EMA(21) at the current close; both EMAs
  use data only through that close.

For the 30m and 1h timeframes the default outcome horizon is 24 hours
(respectively 48 and 24 bars). The signal is known at candle close, and the
hypothetical entry is the next candle's open. A win requires the +10% high to
be touched before the -8% low during the horizon. A stop touched first or no
target touch is a non-win. If a candle touches both target and stop and order
cannot be determined from OHLCV, that observation is excluded as ambiguous.
Incomplete horizon outcomes are excluded. To limit repeated correlated
examples, each pattern's observations are separated by at least one full
horizon per instrument/timeframe.

Qualification requires at least 30 resolved historical observations and a
95% Wilson score lower bound of at least 0.50. Wilson lower bound is computed
as:

`(p + z²/(2n) - z*sqrt(p*(1-p)/n + z²/(4n²))) / (1 + z²/n)`,

where `p=wins/n`, `n` is the number of resolved observations, and `z=1.96`.
These thresholds are configurable; an unqualified or under-sampled pattern
cannot enter a trade. Results are empirical filters, not a promise of future
returns.

## Execution and risk rules

An entry is a long market order. Before it, the bot requests 5x leverage and
ISOLATED margin. After entry it places a reduce-only take-profit-market and
stop-market order using MARK_PRICE triggers. Because Binance's market entry
and two protective orders are separate API calls, they are not atomic. If
either protective order fails, the bot logs the failure and attempts an
immediate reduce-only market close. If that close also fails, manual
intervention is required; the dashboard/API reports the operational error.
At startup, untracked exchange positions or missing persisted protective
orders pause further entries.

The target is a 5% return on isolated margin after estimated round-trip taker
fees: with leverage `L`, required price return is
`0.05/L + 2*taker_fee_rate`; default 5x and 0.05% per side yield a 1.10% price
target. Actual fills, funding, slippage, and fee tier can change realized P&L.
The configurable hard stop defaults to an 8% underlying price decline (about
40% of margin at 5x before fees), not an account-level liquidation guarantee.

Total initial margin across bot trades is capped at 20% of wallet balance,
divided evenly among up to three concurrent positions; available balance is
also enforced. One position per symbol is permitted. Exchange precision
filters are applied and exchange rejections are logged, not silently retried
as successful orders.

## Run

Copy `.env.example` to `.env` and keep the safe defaults for paper trading.
Run `python bot_app.py` and open `http://localhost:5000`. The dashboard starts
the polling worker on first request. Use a dedicated Futures account and
Testnet credentials before considering any live deployment. This software is
not financial advice and does not guarantee protection from liquidation or
loss.
