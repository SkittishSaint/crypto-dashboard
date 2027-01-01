import math

import pandas as pd


PATTERNS = ("bullish_engulfing", "breakout_20", "ema_cross_9_21")
TIMEFRAME_MINUTES = {"30m": 30, "1h": 60}


def candle_frame(raw):
    columns = [
        "open_time", "open", "high", "low", "close", "volume", "close_time",
        "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "ignore",
    ]
    frame = pd.DataFrame(raw, columns=columns)
    for name in ("open", "high", "low", "close", "volume"):
        frame[name] = pd.to_numeric(frame[name], errors="coerce")
    frame["open_time"] = pd.to_numeric(frame["open_time"], errors="coerce").astype("Int64")
    return frame.dropna(subset=["open", "high", "low", "close", "volume", "open_time"]).reset_index(drop=True)


def setup_signals(frame):
    """Return setup names indexed by their completed signal candle."""
    if len(frame) < 22:
        return {}
    o, h, c, v = frame["open"], frame["high"], frame["close"], frame["volume"]
    prior_o, prior_c = o.shift(1), c.shift(1)
    bullish_engulfing = (
        (prior_c < prior_o) & (c > o) &
        (o <= prior_c) & (c >= prior_o)
    )
    prior_high = h.shift(1).rolling(20, min_periods=20).max()
    prior_volume_median = v.shift(1).rolling(20, min_periods=20).median()
    breakout = (c > prior_high) & (v > prior_volume_median)
    ema_fast = c.ewm(span=9, adjust=False, min_periods=9).mean()
    ema_slow = c.ewm(span=21, adjust=False, min_periods=21).mean()
    cross = (ema_fast > ema_slow) & (ema_fast.shift(1) <= ema_slow.shift(1))
    signals = {}
    for i in range(len(frame)):
        names = []
        if bool(bullish_engulfing.iloc[i]):
            names.append("bullish_engulfing")
        if bool(breakout.iloc[i]):
            names.append("breakout_20")
        if bool(cross.iloc[i]):
            names.append("ema_cross_9_21")
        if names:
            signals[i] = names
    return signals


def wilson_lower_bound(wins, samples, z=1.96):
    if samples <= 0:
        return 0.0
    rate = wins / samples
    denominator = 1 + z * z / samples
    center = rate + z * z / (2 * samples)
    margin = z * math.sqrt(rate * (1 - rate) / samples + z * z / (4 * samples * samples))
    return max(0.0, (center - margin) / denominator)


def evaluate_patterns(frame, timeframe, target_fraction=0.10, stop_fraction=0.08,
                      lookahead_hours=24, min_observations=30, min_wilson_lower=0.50):
    """Evaluate completed-candle setups with next-open entries and conservative OHLC labels."""
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    signals = setup_signals(frame)
    horizon = max(1, lookahead_hours * 60 // TIMEFRAME_MINUTES[timeframe])
    stats = {name: {"wins": 0, "samples": 0, "ambiguous": 0, "last_signal": None}
             for name in PATTERNS}
    last_used = {name: -horizon for name in PATTERNS}
    for index, names in signals.items():
        for name in names:
            if index - last_used[name] < horizon:
                continue
            entry_index = index + 1
            end = min(len(frame), entry_index + horizon)
            if end - entry_index < horizon:
                continue
            entry = float(frame["open"].iloc[entry_index])
            if not math.isfinite(entry) or entry <= 0:
                continue
            target, stop = entry * (1 + target_fraction), entry * (1 - stop_fraction)
            outcome = None
            ambiguous = False
            for future_index in range(entry_index, end):
                high = float(frame["high"].iloc[future_index])
                low = float(frame["low"].iloc[future_index])
                hit_target, hit_stop = high >= target, low <= stop
                if hit_target and hit_stop:
                    ambiguous = True
                    break
                if hit_target:
                    outcome = True
                    break
                if hit_stop:
                    outcome = False
                    break
            last_used[name] = index
            item = stats[name]
            if ambiguous:
                item["ambiguous"] += 1
                continue
            item["samples"] += 1
            item["wins"] += int(outcome is True)
            item["last_signal"] = int(frame["open_time"].iloc[index])

    for name, item in stats.items():
        samples, wins = item["samples"], item["wins"]
        item["win_rate"] = wins / samples if samples else 0.0
        item["wilson_lower_bound"] = wilson_lower_bound(wins, samples)
        item["qualified"] = samples >= min_observations and item["wilson_lower_bound"] >= min_wilson_lower
    # The caller passes completed candles only; the final row is actionable.
    latest_index = len(frame) - 1
    candidates = [
        {"pattern": name, "timestamp": int(frame["open_time"].iloc[latest_index])}
        for name in signals.get(latest_index, [])
    ] if latest_index >= 0 else []
    return {"patterns": stats, "candidates": candidates, "horizon_bars": horizon}
