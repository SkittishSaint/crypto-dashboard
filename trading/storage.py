import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS matches (
                    id INTEGER PRIMARY KEY,
                    symbol TEXT NOT NULL, timeframe TEXT NOT NULL, pattern TEXT NOT NULL,
                    candle_time INTEGER NOT NULL, qualified INTEGER NOT NULL,
                    win_rate REAL NOT NULL, wilson_lower REAL NOT NULL, samples INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(symbol, timeframe, pattern, candle_time)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY,
                    symbol TEXT NOT NULL, timeframe TEXT NOT NULL, pattern TEXT NOT NULL,
                    entry_price REAL NOT NULL, quantity REAL NOT NULL, stop_price REAL NOT NULL,
                    target_price REAL NOT NULL, opened_at TEXT NOT NULL,
                    status TEXT NOT NULL, dry_run INTEGER NOT NULL, details TEXT NOT NULL,
                    signal_time INTEGER NOT NULL DEFAULT 0
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(trades)")}
            if "signal_time" not in columns:
                db.execute("ALTER TABLE trades ADD COLUMN signal_time INTEGER NOT NULL DEFAULT 0")
            db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS unique_trade_signal
                ON trades(symbol, timeframe, pattern, signal_time)
            """)

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def add_match(self, symbol, timeframe, pattern, candle_time, stat):
        with self._lock, self._connect() as db:
            db.execute(
                """INSERT OR IGNORE INTO matches
                   (symbol,timeframe,pattern,candle_time,qualified,win_rate,wilson_lower,samples,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (symbol, timeframe, pattern, candle_time, int(stat["qualified"]),
                 stat["win_rate"], stat["wilson_lower_bound"], stat["samples"], utc_now()),
            )

    def add_trade(self, trade):
        with self._lock, self._connect() as db:
            cursor = db.execute(
                """INSERT OR IGNORE INTO trades
                   (symbol,timeframe,pattern,entry_price,quantity,stop_price,target_price,
                    opened_at,status,dry_run,details,signal_time)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (trade["symbol"], trade["timeframe"], trade["pattern"], trade["entry_price"],
                 trade["quantity"], trade["stop_price"], trade["target_price"], trade["opened_at"],
                 "OPEN", int(trade["dry_run"]), json.dumps(trade), trade["opened_candle_time"]),
            )
            if cursor.rowcount == 0:
                return None
            trade["id"] = cursor.lastrowid
            return trade

    def close_trade(self, trade_id, exit_price, reason):
        with self._lock, self._connect() as db:
            db.execute(
                "UPDATE trades SET status=?, details=? WHERE id=? AND status='OPEN'",
                (reason, json.dumps({"exit_price": exit_price, "closed_at": utc_now()}), trade_id),
            )

    def active_trades(self):
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT id,details FROM trades WHERE status='OPEN' ORDER BY id"
            ).fetchall()
        result = []
        for row in rows:
            trade = json.loads(row["details"])
            trade["id"] = row["id"]
            result.append(trade)
        return result

    def recent_matches(self, limit=100):
        with self._lock, self._connect() as db:
            rows = db.execute(
                "SELECT * FROM matches ORDER BY candle_time DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]
