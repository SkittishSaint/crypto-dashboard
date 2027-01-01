import logging
import threading
from trading.binance import BinanceClient
from trading.config import Config
from trading.patterns import candle_frame, evaluate_patterns
from trading.storage import Store, utc_now


logger = logging.getLogger(__name__)


class TradingEngine:
    def __init__(self, config=None):
        self.config = config or Config.from_env()
        self.client = BinanceClient(
            self.config.api_key, self.config.secret_key, self.config.testnet
        )
        self.store = Store(self.config.database_path)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._started_at = None
        self._error = None
        self._paused_reason = None
        self._latest_stats = {}
        self._scan_errors = {}
        self._last_scan_at = None
        self._bootstrap_complete = False
        self._history_cache = {}

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self.run_forever, name="futures-trader", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()

    def run_forever(self):
        self._started_at = utc_now()
        logger.info(
            "Trading engine started",
            extra={
                "mode": "dry_run" if self.config.dry_run else ("testnet" if self.config.testnet else "live"),
                "symbols": list(self.config.symbols),
                "timeframes": list(self.config.timeframes),
            },
        )
        while not self._stop.is_set():
            try:
                self.run_once()
                self._error = None
            except Exception as exc:
                self._error = str(exc)
                logger.exception("Trading scan cycle failed")
            self._stop.wait(self.config.poll_seconds)

    def run_once(self):
        if self.config.dry_run:
            live_records = [trade for trade in self.store.active_trades() if not trade.get("dry_run", True)]
            if live_records:
                self._paused_reason = (
                    "Persisted live positions exist; restart with the matching exchange execution mode to reconcile"
                )
        elif not self._bootstrap_complete:
            self._reconcile_account()
            self._bootstrap_complete = True
        if self._paused_reason:
            return

        wallet_balance, available_balance = self._wallet_balances()
        cycle_stats = {}
        cycle_errors = {}
        for symbol in self.config.symbols:
            for timeframe in self.config.timeframes:
                try:
                    raw = self.client.klines(symbol, timeframe, limit=5000)
                    if len(raw) < 2:
                        raise ValueError(f"Binance returned too few candles for {symbol} {timeframe}")
                    frame = candle_frame(raw[:-1])
                    analysis = evaluate_patterns(
                        frame, timeframe, target_fraction=self.config.target_move,
                        stop_fraction=self.config.stop_loss,
                        lookahead_hours=self.config.lookahead_hours,
                        min_observations=self.config.min_observations,
                        min_wilson_lower=self.config.min_wilson_lower,
                    )
                    cycle_stats[f"{symbol}:{timeframe}"] = analysis["patterns"]
                    self._record_and_trade(
                        symbol, timeframe, frame, analysis, wallet_balance, available_balance
                    )
                    if self.config.dry_run:
                        self._simulate_exits(symbol, timeframe, frame)
                except Exception as exc:
                    cycle_errors[f"{symbol}:{timeframe}"] = str(exc)
                    logger.exception("Symbol scan failed", extra={"symbol": symbol, "timeframe": timeframe})
        self._latest_stats = cycle_stats
        self._scan_errors = cycle_errors
        self._last_scan_at = utc_now()
        if not self.config.dry_run and self._bootstrap_complete:
            self._sync_positions()

    def _wallet_balances(self):
        if self.config.dry_run:
            return self.config.paper_wallet_usdt, self.config.paper_wallet_usdt
        account = self.client.wallet()
        return (
            float(account.get("totalWalletBalance", 0)),
            float(account.get("availableBalance", 0)),
        )

    def _record_and_trade(self, symbol, timeframe, frame, analysis, wallet_balance, available_balance):
        if frame.empty or not analysis["candidates"]:
            return
        stats = analysis["patterns"]
        for candidate in analysis["candidates"]:
            pattern = candidate["pattern"]
            stat = stats[pattern]
            self.store.add_match(
                symbol, timeframe, pattern, candidate["timestamp"], stat
            )
            if not stat["qualified"]:
                continue
            logger.info(
                "Qualified historical pattern match",
                extra={
                    "symbol": symbol, "timeframe": timeframe, "pattern": pattern,
                    "win_rate": stat["win_rate"], "wilson_lower_bound": stat["wilson_lower_bound"],
                    "samples": stat["samples"],
                },
            )
            if self._paused_reason or self._already_in_symbol(symbol):
                continue
            self._open_trade(
                symbol, timeframe, pattern, float(frame["close"].iloc[-1]),
                wallet_balance, available_balance, int(frame["open_time"].iloc[-1]), stat,
            )
            # A single completed candle must never create multiple entries.
            return

    def _already_in_symbol(self, symbol):
        return any(trade["symbol"] == symbol for trade in self.store.active_trades())

    def _open_trade(self, symbol, timeframe, pattern, price, wallet_balance,
                    available_balance, candle_time, stat):
        active = self.store.active_trades()
        if len(active) >= self.config.max_concurrent_trades:
            return
        if wallet_balance <= 0:
            logger.warning("Trading skipped: wallet balance is not positive")
            return
        total_pool = min(wallet_balance * self.config.max_wallet_fraction, available_balance)
        allocated_margin = sum(float(t.get("margin_usdt", 0)) for t in active)
        slots = self.config.max_concurrent_trades
        margin = min(total_pool / slots, max(0, (total_pool - allocated_margin) / max(1, slots - len(active))))
        if margin <= 0:
            return
        target_fraction = (0.05 / self.config.leverage) + (2 * self.config.taker_fee)

        if self.config.dry_run:
            quantity = margin * self.config.leverage / price
            entry = {
                "entry_price": price,
                "quantity": quantity,
                "stop_price": price * (1 - self.config.stop_loss),
                "target_price": price * (1 + target_fraction),
            }
        else:
            if self._paused_reason:
                return
            entry = self.client.market_entry_with_brackets(
                symbol, margin, self.config.leverage, target_fraction, self.config.stop_loss
            )

        trade = {
            **entry,
            "symbol": symbol,
            "timeframe": timeframe,
            "pattern": pattern,
            "margin_usdt": margin,
            "leverage": self.config.leverage,
            "opened_at": utc_now(),
            "dry_run": self.config.dry_run,
            "mode": "dry-run" if self.config.dry_run else ("testnet" if self.config.testnet else "live"),
            "historical_win_rate": stat["win_rate"],
            "historical_wilson_lower_bound": stat["wilson_lower_bound"],
            "historical_samples": stat["samples"],
            "opened_candle_time": candle_time,
        }
        if self.store.add_trade(trade) is None:
            logger.warning(
                "Duplicate signal was not entered",
                extra={"symbol": symbol, "timeframe": timeframe, "pattern": pattern},
            )
            return
        logger.info(
            "Long position opened",
            extra={
                "symbol": symbol, "pattern": pattern, "dry_run": self.config.dry_run,
                "quantity": trade["quantity"], "entry_price": trade["entry_price"],
                "stop_price": trade["stop_price"], "target_price": trade["target_price"],
                "margin_usdt": margin,
            },
        )

    def _simulate_exits(self, symbol, timeframe, frame):
        if frame.empty:
            return
        candle = frame.iloc[-1]
        for trade in self.store.active_trades():
            if (not trade.get("dry_run", True) or trade["symbol"] != symbol
                    or trade["timeframe"] != timeframe):
                continue
            if int(candle["open_time"]) <= int(trade.get("opened_candle_time", 0)):
                continue
            high, low = float(candle["high"]), float(candle["low"])
            # If both prices occur inside one OHLC candle, assume the stop was first.
            if low <= trade["stop_price"]:
                self.store.close_trade(trade["id"], trade["stop_price"], "STOP_LOSS")
                logger.info("Dry-run position stopped", extra={"symbol": symbol, "trade_id": trade["id"]})
            elif high >= trade["target_price"]:
                self.store.close_trade(trade["id"], trade["target_price"], "TAKE_PROFIT")
                logger.info("Dry-run position reached take profit", extra={"symbol": symbol, "trade_id": trade["id"]})

    def _reconcile_account(self):
        execution_mode = "testnet" if self.config.testnet else "live"
        mismatched = [
            trade for trade in self.store.active_trades()
            if not trade.get("dry_run", False) and trade.get("mode") != execution_mode
        ]
        if mismatched:
            self._paused_reason = (
                "Persisted positions belong to a different Binance environment; refusing to reconcile"
            )
            logger.error("Trading paused because exchange mode changed with active positions")
            return
        mode = self.client.position_mode()
        if str(mode.get("dualSidePosition", False)).lower() == "true":
            self._paused_reason = "Binance Hedge Mode is enabled; switch to one-way mode before using this bot"
            logger.error("Trading paused because the account is in Hedge Mode")
            return
        positions = self.client.position_risk()
        live_positions = {
            item["symbol"]: float(item["positionAmt"])
            for item in positions if float(item.get("positionAmt", 0)) != 0
        }
        all_active = self.store.active_trades()
        for trade in all_active:
            if trade.get("dry_run", False):
                self.store.close_trade(trade["id"], trade["entry_price"], "PAPER_SESSION_ENDED")
        recorded = {
            trade["symbol"]: trade for trade in all_active if not trade.get("dry_run", False)
        }
        for symbol, trade in recorded.items():
            if symbol not in live_positions:
                self._cancel_stale_orders(symbol)
                self.store.close_trade(trade["id"], trade["entry_price"], "CLOSED_EXTERNALLY")
                continue
            orders = self.client.open_orders(symbol)
            order_ids = {item.get("orderId") for item in orders}
            expected_ids = {
                trade.get("take_profit_order_id"), trade.get("stop_loss_order_id")
            }
            if not expected_ids.issubset(order_ids):
                self._paused_reason = f"Missing protective orders for existing {symbol} position"
                logger.error("Trading paused: protective order reconciliation failed", extra={"symbol": symbol})
                self._close_unprotected_position(symbol, live_positions[symbol])
        untracked = set(live_positions) - set(recorded)
        if untracked:
            self._paused_reason = "Untracked open positions found: " + ", ".join(sorted(untracked))
            logger.error("Trading paused because exchange positions are not tracked", extra={"symbols": sorted(untracked)})
        for symbol in self.config.symbols:
            if symbol not in live_positions and symbol not in recorded and self.client.open_orders(symbol):
                self._paused_reason = f"Untracked open orders found for {symbol}"
                logger.error("Trading paused because exchange orders are not tracked", extra={"symbol": symbol})

    def _sync_positions(self):
        positions = self.client.position_risk()
        live = {item["symbol"] for item in positions if float(item.get("positionAmt", 0)) != 0}
        active = self.store.active_trades()
        for trade in active:
            if trade["symbol"] not in live:
                self._cancel_stale_orders(trade["symbol"])
                self.store.close_trade(trade["id"], trade["entry_price"], "CLOSED_ON_EXCHANGE")
                continue
            orders = self.client.open_orders(trade["symbol"])
            order_ids = {item.get("orderId") for item in orders}
            expected_ids = {trade.get("take_profit_order_id"), trade.get("stop_loss_order_id")}
            if not expected_ids.issubset(order_ids):
                self._paused_reason = f"Missing protective orders for active {trade['symbol']} position"
                logger.error("Trading paused: protective order reconciliation failed", extra={"symbol": trade["symbol"]})
                amount = next(
                    float(item["positionAmt"]) for item in positions
                    if item["symbol"] == trade["symbol"] and float(item["positionAmt"]) != 0
                )
                self._close_unprotected_position(trade["symbol"], amount)
        tracked_symbols = {trade["symbol"] for trade in active}
        untracked = live - tracked_symbols
        if untracked:
            self._paused_reason = "Untracked open positions found: " + ", ".join(sorted(untracked))
            logger.error("Trading paused because exchange positions are not tracked", extra={"symbols": sorted(untracked)})

    def _cancel_stale_orders(self, symbol):
        try:
            self.client.cancel_all_orders(symbol)
        except Exception as exc:
            self._paused_reason = f"Unable to cancel stale protective orders for {symbol}"
            logger.exception("Failed to cancel stale orders", extra={"symbol": symbol, "error": str(exc)})

    def _close_unprotected_position(self, symbol, amount):
        try:
            self.client.cancel_all_orders(symbol)
            self.client.close_position(symbol, abs(amount))
        except Exception:
            self._paused_reason = f"Could not close unprotected {symbol} position; manual intervention required"
            logger.exception("Emergency close failed for unprotected position", extra={"symbol": symbol})

    def status(self):
        with self._lock:
            return {
                "state": "paused" if self._paused_reason else ("error" if self._error else "running"),
                "mode": "dry-run" if self.config.dry_run else ("testnet" if self.config.testnet else "live"),
                "started_at": self._started_at,
                "last_scan_at": self._last_scan_at,
                "error": self._error,
                "scan_errors": self._scan_errors,
                "paused_reason": self._paused_reason,
                "symbols": list(self.config.symbols),
                "timeframes": list(self.config.timeframes),
                "leverage": self.config.leverage,
                "active_trades": self.store.active_trades(),
                "recent_matches": self.store.recent_matches(),
                "pattern_stats": self._latest_stats,
            }
