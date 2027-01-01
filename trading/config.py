import os
import math
from dataclasses import dataclass
from pathlib import Path


def load_env_file(path=".env"):
    """Load simple KEY=VALUE entries without overriding the process environment."""
    env_path = Path(path)
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if value[:1] in {"'", '"'} and value[-1:] == value[:1]:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def _bool(name, default):
    value = os.getenv(name, str(default)).strip().lower()
    if value not in {"true", "false", "1", "0", "yes", "no"}:
        raise ValueError(f"{name} must be true or false")
    return value in {"true", "1", "yes"}


def _float(name, default, minimum=0):
    value = float(os.getenv(name, str(default)))
    if not math.isfinite(value) or value < minimum:
        raise ValueError(f"{name} must be finite and at least {minimum}")
    return value


@dataclass(frozen=True)
class Config:
    api_key: str
    secret_key: str
    dry_run: bool
    testnet: bool
    allow_live_trading: bool
    symbols: tuple
    timeframes: tuple
    leverage: int
    target_move: float
    stop_loss: float
    taker_fee: float
    lookahead_hours: int
    min_observations: int
    min_wilson_lower: float
    max_wallet_fraction: float
    max_concurrent_trades: int
    poll_seconds: int
    paper_wallet_usdt: float
    database_path: str

    @property
    def trading_enabled(self):
        return not self.dry_run

    @classmethod
    def from_env(cls):
        load_env_file()
        dry_run = _bool("DRY_RUN", True)
        testnet = _bool("BINANCE_TESTNET", True)
        allow_live = _bool("ALLOW_LIVE_TRADING", False)
        api_key = os.getenv("BINANCE_API_KEY", "").strip()
        secret_key = os.getenv("BINANCE_SECRET_KEY", "").strip()
        if not dry_run and (not api_key or not secret_key):
            raise ValueError("BINANCE_API_KEY and BINANCE_SECRET_KEY are required when DRY_RUN=false")
        if not dry_run and not testnet and not allow_live:
            raise ValueError("Live orders require ALLOW_LIVE_TRADING=true as an explicit second opt-in")

        symbols = tuple(dict.fromkeys(
            item.strip().upper()
            for item in os.getenv(
                "BINANCE_SYMBOLS", "BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,DOGEUSDT"
            ).split(",")
            if item.strip()
        ))
        timeframes = tuple(dict.fromkeys(
            item.strip() for item in os.getenv("TIMEFRAMES", "30m,1h").split(",") if item.strip()
        ))
        if not symbols:
            raise ValueError("BINANCE_SYMBOLS must contain at least one symbol")
        if not timeframes or any(item not in {"30m", "1h"} for item in timeframes):
            raise ValueError("TIMEFRAMES may contain only 30m and 1h")
        leverage = int(os.getenv("LEVERAGE", "5"))
        if not 1 <= leverage <= 125:
            raise ValueError("LEVERAGE must be between 1 and 125")
        max_concurrent = int(os.getenv("MAX_CONCURRENT_TRADES", "3"))
        if max_concurrent < 1:
            raise ValueError("MAX_CONCURRENT_TRADES must be at least 1")
        stop_loss = _float("STOP_LOSS_PRICE_FRACTION", 0.08)
        target_move = _float("HISTORICAL_TARGET_MOVE", 0.10)
        if not 0 < stop_loss <= 0.10 or not 0 < target_move < 1:
            raise ValueError("Stop loss must be greater than 0 and at most 10%; target must be between 0 and 1")
        lower_bound = _float("MIN_WILSON_LOWER_BOUND", 0.50)
        if lower_bound > 1:
            raise ValueError("MIN_WILSON_LOWER_BOUND must not exceed 1")
        wallet_fraction = _float("MAX_WALLET_FRACTION", 0.20)
        if wallet_fraction > 0.20:
            raise ValueError("MAX_WALLET_FRACTION must not exceed the 20% risk cap")
        lookahead_hours = int(os.getenv("HISTORICAL_LOOKAHEAD_HOURS", "24"))
        min_observations = int(os.getenv("MIN_PATTERN_OBSERVATIONS", "30"))
        if lookahead_hours < 1 or min_observations < 1:
            raise ValueError("Historical horizon and minimum observations must be positive")
        taker_fee = _float("TAKER_FEE_RATE", 0.0005)
        if taker_fee >= 1:
            raise ValueError("TAKER_FEE_RATE must be less than 1")

        return cls(
            api_key=api_key,
            secret_key=secret_key,
            dry_run=dry_run,
            testnet=testnet,
            allow_live_trading=allow_live,
            symbols=symbols,
            timeframes=timeframes,
            leverage=leverage,
            target_move=target_move,
            stop_loss=stop_loss,
            taker_fee=taker_fee,
            lookahead_hours=lookahead_hours,
            min_observations=min_observations,
            min_wilson_lower=lower_bound,
            max_wallet_fraction=wallet_fraction,
            max_concurrent_trades=max_concurrent,
            poll_seconds=max(15, int(os.getenv("POLL_SECONDS", "60"))),
            paper_wallet_usdt=_float("PAPER_WALLET_USDT", 10000),
            database_path=os.getenv("BOT_DATABASE_PATH", "data/trading_bot.sqlite3"),
        )
