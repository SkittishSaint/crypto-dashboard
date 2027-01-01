import tempfile
import unittest
from pathlib import Path

from trading.storage import Store, utc_now


class StoreTests(unittest.TestCase):
    def test_signal_is_persisted_and_cannot_be_entered_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(str(Path(directory) / "bot.sqlite3"))
            trade = {
                "symbol": "BTCUSDT",
                "timeframe": "30m",
                "pattern": "breakout_20",
                "entry_price": 100.0,
                "quantity": 0.1,
                "stop_price": 92.0,
                "target_price": 101.1,
                "opened_at": utc_now(),
                "opened_candle_time": 1_700_000_000_000,
                "dry_run": True,
            }
            opened = store.add_trade(trade.copy())
            self.assertIsNotNone(opened)
            self.assertIsNone(store.add_trade(trade.copy()))
            self.assertEqual(len(store.active_trades()), 1)

            store.close_trade(opened["id"], 101.1, "TAKE_PROFIT")
            self.assertEqual(store.active_trades(), [])
            self.assertEqual(Store(str(Path(directory) / "bot.sqlite3")).active_trades(), [])


if __name__ == "__main__":
    unittest.main()
