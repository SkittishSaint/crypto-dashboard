from flask import Flask, render_template
import requests
import pandas as pd
import os



# Model 1 import
from models.model_1_patterns.signal_generator import generate_pattern_signal

app = Flask(__name__)

# 10 coins (safe API usage)
COINS = {
    "bitcoin": "BTC",
    "ethereum": "ETH",
    "solana": "SOL",
    "dogecoin": "DOGE",
    "act-i-the-ai-prophecy": "ACT",
    "peanut-the-squirrel": "PNUT",
    "banana-for-scale-2": "BANANAS31",
    "turbo": "TURBO",
    "pudgy-penguins": "PENGU",
    "broccoli": "BROCOLLI"
}

def fetch_15m_prices(coin_id):
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}/market_chart"
    params = {
        "vs_currency": "usd",
        "days": 1   # gives ~15m granularity
    }
    response = requests.get(url, params=params).json()
    prices = [p[1] for p in response["prices"]]
    return pd.DataFrame({"price": prices})

@app.route("/")
def dashboard():
    results = []

    for coin_id, symbol in COINS.items():
        try:
            df = fetch_15m_prices(coin_id)
            pattern, signal, _ = generate_pattern_signal(df)

            results.append({
                "coin": symbol,
                "pattern": pattern,
                "signal": signal
            })

        except Exception as e:
            results.append({
                "coin": symbol,
                "pattern": "Error",
                "signal": "N/A"
            })

    return render_template("dashboard.html", results=results)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
