from .pattern_detector import *

def generate_pattern_signal(df):
    swing_highs, swing_lows = find_swings(df)

    conf = inverse_hs_confidence(df, swing_lows)
    if conf:
        return "Inverse Head & Shoulders", "BUY", conf

    conf = double_bottom_confidence(df, swing_lows)
    if conf:
        return "Double Bottom", "BUY", conf

    conf = ascending_triangle_confidence(df, swing_highs, swing_lows)
    if conf:
        return "Ascending Triangle", "BUY", conf

    engulf = engulfing_confidence(df)
    if engulf:
        direction, conf = engulf
        return "Bullish Engulfing" if direction == "BULLISH" else "Bearish Engulfing", \
               "BUY" if direction == "BULLISH" else "SELL", conf

    conf = hs_confidence(df, swing_highs)
    if conf:
        return "Head & Shoulders", "SELL", conf

    conf = double_top_confidence(df, swing_highs)
    if conf:
        return "Double Top", "SELL", conf

    return "No Clear Pattern", "HOLD", 0.0
