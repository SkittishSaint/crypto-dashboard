import pandas as pd

def is_recent(index, df_len, lookback=15):
    """
    Checks whether a swing index is within the recent lookback window.
    """
    return index >= df_len - lookback


def find_swings(df, window=3):
    """
    Identifies swing highs and swing lows.
    window = how many points on each side
    """
    df = df.dropna().reset_index(drop=True)

    swing_highs = []
    swing_lows = []

    for i in range(window, len(df) - window):
        high = df["price"].iloc[i]
        left = df["price"].iloc[i - window:i]
        right = df["price"].iloc[i + 1:i + window + 1]

        if high > left.max() and high > right.max():
            swing_highs.append(i)

        if high < left.min() and high < right.min():
            swing_lows.append(i)

    return swing_highs, swing_lows


def detect_head_and_shoulders(df, swing_highs, tolerance=0.03):
    """
    Detects Head & Shoulders pattern
    Returns True if pattern found
    """
    if len(swing_highs) < 3:
        return False

    for i in range(len(swing_highs) - 2):
        left = df["price"].iloc[swing_highs[i]]
        head = df["price"].iloc[swing_highs[i + 1]]
        right = df["price"].iloc[swing_highs[i + 2]]

        # Head higher than shoulders
        if head > left and head > right:
            # Shoulders approximately equal
            if abs(left - right) / head < tolerance:
                return True

    return False


def detect_inverse_head_and_shoulders(df, swing_lows, tolerance=0.03):
    """
    Detects Inverse Head & Shoulders pattern
    Returns True if pattern found
    """
    if len(swing_lows) < 3:
        return False

    for i in range(len(swing_lows) - 2):
        left = df["price"].iloc[swing_lows[i]]
        head = df["price"].iloc[swing_lows[i + 1]]
        right = df["price"].iloc[swing_lows[i + 2]]

        # Head lower than shoulders
        if head < left and head < right:
            # Shoulders approximately equal
            if abs(left - right) / abs(head) < tolerance:
                return True

    return False

def detect_double_top(df, swing_highs, tolerance=0.02):
    if len(swing_highs) < 2:
        return False

    for i in range(len(swing_highs) - 1):
        first = df["price"].iloc[swing_highs[i]]
        second = df["price"].iloc[swing_highs[i + 1]]

        if abs(first - second) / first < tolerance:
            return True

    return False


def detect_double_bottom(df, swing_lows, tolerance=0.02):
    if len(swing_lows) < 2:
        return False

    for i in range(len(swing_lows) - 1):
        first = df["price"].iloc[swing_lows[i]]
        second = df["price"].iloc[swing_lows[i + 1]]

        if abs(first - second) / first < tolerance:
            return True

    return False


def detect_engulfing(df):
    if len(df) < 3:
        return None

    prev = df["price"].iloc[-2]
    curr = df["price"].iloc[-1]
    prev_prev = df["price"].iloc[-3]

    # Bullish engulfing (strong upward move)
    if curr > prev and prev < prev_prev:
        return "BULLISH"

    # Bearish engulfing (strong downward move)
    if curr < prev and prev > prev_prev:
        return "BEARISH"

    return None


def detect_ascending_triangle(df, swing_highs, swing_lows):
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return False

    highs = [df["price"].iloc[i] for i in swing_highs[-3:]]
    lows = [df["price"].iloc[i] for i in swing_lows[-3:]]

    # Flat resistance & rising support
    if (
    	max(highs) - min(highs) < 0.02 * max(highs)
    	and all(lows[i] < lows[i+1] for i in range(len(lows)-1))
    ):

        return True

    return False

def inverse_hs_confidence(df, swing_lows, tolerance=0.03, lookback=15):
    if len(swing_lows) < 3:
        return None

    n = len(df)

    for i in range(len(swing_lows) - 2):
        # Require the RIGHT shoulder to be recent
        if not is_recent(swing_lows[i + 2], n, lookback):
            continue

        left = df["price"].iloc[swing_lows[i]]
        head = df["price"].iloc[swing_lows[i + 1]]
        right = df["price"].iloc[swing_lows[i + 2]]

        if head < left and head < right:
            symmetry = 1 - abs(left - right) / max(left, right)
            confidence = min(0.9, 0.6 + symmetry * 0.3)

            if confidence > 0.65:
                return round(confidence, 2)

    return None



def hs_confidence(df, swing_highs, tolerance=0.03, lookback=15):
    if len(swing_highs) < 3:
        return None

    n = len(df)

    for i in range(len(swing_highs) - 2):
        if not is_recent(swing_highs[i + 2], n, lookback):
            continue

        left = df["price"].iloc[swing_highs[i]]
        head = df["price"].iloc[swing_highs[i + 1]]
        right = df["price"].iloc[swing_highs[i + 2]]

        if head > left and head > right:
            symmetry = 1 - abs(left - right) / max(left, right)
            confidence = min(0.9, 0.6 + symmetry * 0.3)

            if confidence > 0.65:
                return round(confidence, 2)

    return None



def double_bottom_confidence(df, swing_lows, tolerance=0.02, lookback=15):
    if len(swing_lows) < 2:
        return None

    n = len(df)

    for i in range(len(swing_lows) - 1):
        # Require the second bottom to be recent
        if not is_recent(swing_lows[i + 1], n, lookback):
            continue

        first = df["price"].iloc[swing_lows[i]]
        second = df["price"].iloc[swing_lows[i + 1]]

        diff = abs(first - second) / first
        if diff < tolerance:
            confidence = 0.65 + (tolerance - diff) * 5
            return round(min(confidence, 0.85), 2)

    return None



def double_top_confidence(df, swing_highs, tolerance=0.02, lookback=15):
    if len(swing_highs) < 2:
        return None

    n = len(df)

    for i in range(len(swing_highs) - 1):
        if not is_recent(swing_highs[i + 1], n, lookback):
            continue

        first = df["price"].iloc[swing_highs[i]]
        second = df["price"].iloc[swing_highs[i + 1]]

        diff = abs(first - second) / first
        if diff < tolerance:
            confidence = 0.65 + (tolerance - diff) * 5
            return round(min(confidence, 0.85), 2)

    return None



def ascending_triangle_confidence(df, swing_highs, swing_lows, lookback=15):
    if len(swing_highs) < 3 or len(swing_lows) < 3:
        return None

    n = len(df)

    # Require the most recent high/low to be recent
    if not (is_recent(swing_highs[-1], n, lookback) or is_recent(swing_lows[-1], n, lookback)):
        return None

    highs = [df["price"].iloc[i] for i in swing_highs[-3:]]
    lows = [df["price"].iloc[i] for i in swing_lows[-3:]]

    resistance_range = max(highs) - min(highs)
    resistance_flatness = 1 - (resistance_range / max(highs))

    rising_support = all(lows[i] < lows[i + 1] for i in range(len(lows) - 1))
    if not rising_support:
        return None

    confidence = 0.6 + resistance_flatness * 0.3
    return round(min(confidence, 0.9), 2)



def engulfing_confidence(df):
    if len(df) < 4:
        return None

    p1 = df["price"].iloc[-4]
    p2 = df["price"].iloc[-3]
    p3 = df["price"].iloc[-2]
    p4 = df["price"].iloc[-1]

    # Approximate volatility
    avg_move = abs(p2 - p1) + abs(p3 - p2)
    avg_move /= 2

    # Bullish engulfing
    if p4 > p3 and p3 < p2 and (p4 - p3) > avg_move:
        confidence = 0.65 + min((p4 - p3) / avg_move, 1) * 0.2
        return "BULLISH", round(min(confidence, 0.85), 2)

    # Bearish engulfing
    if p4 < p3 and p3 > p2 and (p3 - p4) > avg_move:
        confidence = 0.65 + min((p3 - p4) / avg_move, 1) * 0.2
        return "BEARISH", round(min(confidence, 0.85), 2)

    return None
