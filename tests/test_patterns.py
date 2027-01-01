import unittest

import pandas as pd

from trading.patterns import evaluate_patterns, setup_signals, wilson_lower_bound


def flat_frame(length):
    return pd.DataFrame({
        "open_time": [i * 1_800_000 for i in range(length)],
        "open": [100.0] * length,
        "high": [101.0] * length,
        "low": [99.0] * length,
        "close": [100.0] * length,
        "volume": [1.0] * length,
    })


class PatternScannerTests(unittest.TestCase):
    def test_breakout_uses_only_prior_twenty_bar_high_and_volume(self):
        frame = flat_frame(23)
        frame.loc[21, ["close", "high", "volume"]] = [102.0, 103.0, 2.0]
        self.assertIn("breakout_20", setup_signals(frame).get(21, []))

    def test_ambiguous_target_and_stop_bar_is_excluded(self):
        frame = flat_frame(71)
        frame.loc[21, ["open", "close"]] = [101.0, 99.0]
        frame.loc[22, ["open", "high", "low", "close"]] = [99.0, 103.0, 98.0, 102.0]
        frame.loc[23, ["high", "low"]] = [113.0, 90.0]
        result = evaluate_patterns(
            frame, "30m", min_observations=1, min_wilson_lower=0
        )
        stats = result["patterns"]["bullish_engulfing"]
        self.assertEqual(stats["ambiguous"], 1)
        self.assertEqual(stats["samples"], 0)

    def test_wilson_lower_bound_is_conservative(self):
        lower = wilson_lower_bound(8, 10)
        self.assertGreater(lower, 0)
        self.assertLess(lower, 0.8)


if __name__ == "__main__":
    unittest.main()
