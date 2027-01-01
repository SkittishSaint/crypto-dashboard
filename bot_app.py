import json
import logging
import os
import threading
from datetime import datetime, timezone

from flask import Flask, jsonify, render_template

from trading.config import Config
from trading.engine import TradingEngine


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
        }
        for key in (
            "symbol", "timeframe", "pattern", "dry_run", "mode", "quantity",
            "entry_price", "stop_price", "target_price", "margin_usdt",
            "win_rate", "wilson_lower_bound", "samples", "status",
            "retry_seconds", "path", "trade_id", "symbols",
        ):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


handler = logging.StreamHandler()
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])
logger = logging.getLogger(__name__)

app = Flask(__name__)
_engine = None
_engine_error = None
_engine_lock = threading.Lock()


def _get_engine():
    global _engine, _engine_error
    if _engine is not None or _engine_error is not None:
        return _engine
    with _engine_lock:
        if _engine is None and _engine_error is None:
            try:
                _engine = TradingEngine(Config.from_env())
                _engine.start()
            except Exception as exc:
                _engine_error = str(exc)
                logger.exception("Trading engine initialization failed")
    return _engine


@app.get("/")
def dashboard():
    engine = _get_engine()
    status = engine.status() if engine else {
        "state": "configuration_error", "mode": "unknown", "error": _engine_error,
        "active_trades": [], "recent_matches": [], "pattern_stats": {},
        "symbols": [], "timeframes": [], "scan_errors": {},
    }
    return render_template("trading_dashboard.html", status=status)


@app.get("/api/status")
def api_status():
    engine = _get_engine()
    if engine is None:
        return jsonify({"state": "configuration_error", "error": _engine_error}), 503
    return jsonify(engine.status())


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)))
