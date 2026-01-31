from .signal_generator import generate_pattern_signal

def backtest_pattern_strategy(df, initial_capital=10000):
    capital = initial_capital
    coins = 0
    portfolio = []

    for i in range(10, len(df)):
        current_price = df["price"].iloc[i]
        subset = df.iloc[:i]

        signal = generate_pattern_signal(subset)

        if signal == "BUY" and capital > 0:
            coins = capital / current_price
            capital = 0

        elif signal == "SELL" and coins > 0:
            capital = coins * current_price
            coins = 0

        portfolio_value = capital + coins * current_price
        portfolio.append(portfolio_value)

    return portfolio
