import hashlib
import hmac
import logging
import time
import uuid
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from urllib.parse import urlencode

import requests


logger = logging.getLogger(__name__)


class BinanceError(RuntimeError):
    pass


class BinanceUncertainError(BinanceError):
    """The request may have reached Binance although its response was lost."""


class BinanceClient:
    def __init__(self, api_key="", secret_key="", testnet=True, timeout=10, session=None):
        self.api_key = api_key
        self.secret_key = secret_key
        self.base_url = (
            "https://testnet.binancefuture.com" if testnet else "https://fapi.binance.com"
        )
        self.timeout = timeout
        self.session = session or requests.Session()
        self._exchange_info = None

    def _request(self, method, path, params=None, signed=False):
        params = dict(params or {})
        headers = {}
        if signed:
            if not self.api_key or not self.secret_key:
                raise BinanceError("Signed Binance requests require API credentials")
            params["timestamp"] = int(time.time() * 1000)
            params["recvWindow"] = 5000
            query = urlencode(params)
            params["signature"] = hmac.new(
                self.secret_key.encode("utf-8"), query.encode("utf-8"), hashlib.sha256
            ).hexdigest()
            headers["X-MBX-APIKEY"] = self.api_key

        retryable = method.upper() in {"GET", "DELETE"}
        max_attempts = 4 if retryable else 1
        for attempt in range(max_attempts):
            try:
                response = self.session.request(
                    method, self.base_url + path, params=params, headers=headers,
                    timeout=self.timeout,
                )
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt + 1 < max_attempts:
                        delay = min(float(response.headers.get("Retry-After", 2 ** attempt)), 10)
                        logger.warning(
                            "Binance request throttled or unavailable",
                            extra={"path": path, "status": response.status_code, "retry_seconds": delay},
                        )
                        time.sleep(delay)
                        continue
                try:
                    payload = response.json()
                except ValueError:
                    payload = {}
                if not response.ok:
                    message = payload.get("msg", f"HTTP {response.status_code}")
                    code = payload.get("code")
                    if code == -4046:
                        return payload
                    if not retryable and (response.status_code == 429 or response.status_code >= 500):
                        raise BinanceUncertainError(
                            f"Binance {method} {path} has an uncertain result (HTTP {response.status_code})"
                        )
                    raise BinanceError(f"Binance {method} {path} failed ({code}): {message}")
                return payload
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt + 1 == max_attempts:
                    error_type = BinanceUncertainError if not retryable else BinanceError
                    if error_type is BinanceUncertainError:
                        raise error_type(
                            f"Binance {method} {path} response was lost; request result is uncertain"
                        ) from exc
                    raise BinanceError(f"Binance network request failed: {exc.__class__.__name__}") from exc
                time.sleep(2 ** attempt)
        raise BinanceError(f"Binance request failed after retries: {path}")

    def klines(self, symbol, interval, limit=1000):
        interval_ms = {"30m": 30 * 60_000, "1h": 60 * 60_000}.get(interval)
        if interval_ms is None:
            raise ValueError(f"Unsupported kline interval: {interval}")
        result = []
        start_time = None
        while len(result) < limit:
            params = {"symbol": symbol, "interval": interval, "limit": min(limit - len(result), 1500)}
            if start_time is not None:
                params["startTime"] = start_time
            batch = self._request("GET", "/fapi/v1/klines", params)
            if not batch:
                break
            result.extend(batch)
            if len(batch) < params["limit"]:
                break
            start_time = int(batch[-1][0]) + interval_ms
        return result[:limit]

    def exchange_info(self):
        if self._exchange_info is None:
            self._exchange_info = self._request("GET", "/fapi/v1/exchangeInfo")
        return self._exchange_info

    def _signed(self, method, path, **params):
        return self._request(method, path, params=params, signed=True)

    def wallet(self):
        return self._signed("GET", "/fapi/v2/account")

    def position_risk(self):
        return self._signed("GET", "/fapi/v2/positionRisk")

    def open_orders(self, symbol):
        return self._signed("GET", "/fapi/v1/openOrders", symbol=symbol)

    def cancel_all_orders(self, symbol):
        return self._signed("DELETE", "/fapi/v1/allOpenOrders", symbol=symbol)

    def position_mode(self):
        return self._signed("GET", "/fapi/v1/positionSide/dual")

    def close_position(self, symbol, quantity):
        signed_quantity = Decimal(str(quantity))
        side = "BUY" if signed_quantity < 0 else "SELL"
        quantity = signed_quantity.copy_abs().normalize()
        return self._signed(
            "POST", "/fapi/v1/order", symbol=symbol, side=side, type="MARKET",
            quantity=format(quantity, "f"), reduceOnly="true",
            newClientOrderId=f"bot_close_{uuid.uuid4().hex[:24]}",
        )

    def set_isolated_leverage(self, symbol, leverage):
        self._signed("POST", "/fapi/v1/marginType", symbol=symbol, marginType="ISOLATED")
        return self._signed("POST", "/fapi/v1/leverage", symbol=symbol, leverage=leverage)

    def filters(self, symbol):
        info = self.exchange_info()
        pair = next((item for item in info["symbols"] if item["symbol"] == symbol), None)
        if not pair or pair.get("status") != "TRADING":
            raise BinanceError(f"{symbol} is not an active Binance Futures symbol")
        return {item["filterType"]: item for item in pair["filters"]}

    @staticmethod
    def _round_step(value, step, rounding):
        value, step = Decimal(str(value)), Decimal(str(step))
        return (value / step).to_integral_value(rounding=rounding) * step

    def market_entry_with_brackets(self, symbol, margin_usdt, leverage, target_fraction, stop_fraction):
        filters = self.filters(symbol)
        leverage_result = self.set_isolated_leverage(symbol, leverage)
        if int(leverage_result.get("leverage", 0)) != leverage:
            raise BinanceError(f"Binance did not apply the requested {leverage}x leverage for {symbol}")
        market_lot = filters.get("MARKET_LOT_SIZE") or filters["LOT_SIZE"]
        step = market_lot["stepSize"]
        mark_price = Decimal(str(self._mark_price(symbol)))
        quantity = self._round_step(
            Decimal(str(margin_usdt)) * leverage / mark_price,
            step, ROUND_DOWN,
        )
        if quantity <= 0 or quantity < Decimal(market_lot["minQty"]):
            raise BinanceError(f"Calculated order quantity is below the minimum for {symbol}")
        notional_filter = filters.get("MIN_NOTIONAL") or filters.get("NOTIONAL")
        if notional_filter:
            minimum_notional = Decimal(str(
                notional_filter.get("notional", notional_filter.get("minNotional", "0"))
            ))
            if quantity * mark_price < minimum_notional:
                raise BinanceError(f"Calculated order is below the minimum notional for {symbol}")

        client_order_id = f"bot_entry_{uuid.uuid4().hex[:24]}"
        try:
            order = self._signed(
                "POST", "/fapi/v1/order", symbol=symbol, side="BUY", type="MARKET",
                quantity=format(quantity, "f"), newClientOrderId=client_order_id,
            )
        except BinanceUncertainError:
            # A timed-out POST may have been accepted by Binance. Resolve its
            # client ID before doing anything that could duplicate the entry.
            try:
                order = self._signed(
                    "GET", "/fapi/v1/order", symbol=symbol,
                    origClientOrderId=client_order_id,
                )
            except BinanceError:
                self._flatten_detected_position(symbol)
                raise
        executed = Decimal(str(order.get("executedQty", "0")))
        quote = Decimal(str(order.get("cumQuote", "0")))
        if executed <= 0:
            self._flatten_detected_position(symbol)
            raise BinanceError(f"Binance returned no executed quantity for {symbol}")
        entry_price = quote / executed if quote > 0 else Decimal(str(self._mark_price(symbol)))
        tick = Decimal(filters["PRICE_FILTER"]["tickSize"])
        target_price = self._round_step(
            entry_price * (1 + Decimal(str(target_fraction))), tick, ROUND_UP
        )
        stop_price = self._round_step(
            entry_price * (1 - Decimal(str(stop_fraction))), tick, ROUND_UP
        )
        try:
            take_profit = self._signed(
                "POST", "/fapi/v1/order", symbol=symbol, side="SELL",
                type="TAKE_PROFIT_MARKET", stopPrice=format(target_price, "f"),
                quantity=format(executed, "f"), reduceOnly="true", workingType="MARK_PRICE",
            )
            stop_loss = self._signed(
                "POST", "/fapi/v1/order", symbol=symbol, side="SELL",
                type="STOP_MARKET", stopPrice=format(stop_price, "f"),
                quantity=format(executed, "f"), reduceOnly="true", workingType="MARK_PRICE",
            )
        except Exception:
            logger.exception("Failed to place protective orders; attempting emergency close", extra={"symbol": symbol})
            try:
                self.cancel_all_orders(symbol)
            except Exception:
                logger.exception("Failed to cancel partially placed protective orders", extra={"symbol": symbol})
            try:
                self._signed(
                    "POST", "/fapi/v1/order", symbol=symbol, side="SELL",
                    type="MARKET", quantity=format(executed, "f"), reduceOnly="true",
                )
            except Exception:
                logger.exception("Emergency close failed; manual intervention is required", extra={"symbol": symbol})
            raise
        return {
            "entry_price": float(entry_price),
            "quantity": float(executed),
            "stop_price": float(stop_price),
            "target_price": float(target_price),
            "entry_order_id": order.get("orderId"),
            "take_profit_order_id": take_profit.get("orderId"),
            "stop_loss_order_id": stop_loss.get("orderId"),
        }

    def _flatten_detected_position(self, symbol):
        try:
            position = next(
                (item for item in self.position_risk()
                 if item["symbol"] == symbol and Decimal(item["positionAmt"]) != 0),
                None,
            )
            if position:
                self.cancel_all_orders(symbol)
                self.close_position(symbol, position["positionAmt"])
        except Exception:
            logger.exception(
                "Could not reconcile or flatten a position after an uncertain entry response",
                extra={"symbol": symbol},
            )

    def _mark_price(self, symbol):
        payload = self._request("GET", "/fapi/v1/premiumIndex", {"symbol": symbol})
        return float(payload["markPrice"])
