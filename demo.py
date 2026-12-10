"""Deterministic synthetic OHLCV data, exclusively for the explicit demo mode."""
import hashlib
import time

import numpy as np


def demo_candles(symbol, timeframe, count=2200):
    step = int(timeframe[:-1]) * {"m": 60_000, "h": 3_600_000, "d": 86_400_000}[timeframe[-1]]
    end = int(time.time() * 1000) // step * step
    seed = int.from_bytes(hashlib.sha256(f"{symbol}:{timeframe}".encode()).digest()[:4], "big")
    rng = np.random.default_rng(seed)
    base = {"BTCUSDT": 60000, "ETHUSDT": 3000, "BNBUSDT": 500,
            "SOLUSDT": 150, "TONUSDT": 5}.get(symbol, 100)
    returns = rng.normal(0, 0.004, count) + np.sin(np.arange(count) / 40) * 0.001
    closes = base * np.exp(np.cumsum(returns))
    opens = np.r_[base, closes[:-1]]
    spread = rng.uniform(0.0005, 0.004, count)
    highs = np.maximum(opens, closes) * (1 + spread)
    lows = np.minimum(opens, closes) * (1 - spread)
    volume = rng.lognormal(4, 0.5, count)
    return [(end - (count - i) * step, float(opens[i]), float(highs[i]),
             float(lows[i]), float(closes[i]), float(volume[i])) for i in range(count)]
