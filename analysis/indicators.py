"""技術指標計算（pandas），供規則引擎與圖表 API 共用。"""
import pandas as pd


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """輸入含 open/high/low/close/volume 的日 K DataFrame（由舊到新），
    回傳附加 ma5/ma20/ma60、KD（9,3,3）、MACD（12,26,9）、vol_ma20 欄位。"""
    out = df.copy()
    close = out["close"].astype(float)

    out["ma5"] = close.rolling(5).mean()
    out["ma20"] = close.rolling(20).mean()
    out["ma60"] = close.rolling(60).mean()
    out["vol_ma20"] = out["volume"].astype(float).rolling(20).mean()

    low_min = out["low"].astype(float).rolling(9).min()
    high_max = out["high"].astype(float).rolling(9).max()
    rsv = ((close - low_min) / (high_max - low_min).replace(0, pd.NA) * 100).fillna(50)
    k_vals, d_vals, k, d = [], [], 50.0, 50.0
    for r in rsv:
        k = k * 2 / 3 + float(r) / 3
        d = d * 2 / 3 + k / 3
        k_vals.append(k)
        d_vals.append(d)
    out["k"] = k_vals
    out["d"] = d_vals

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    out["dif"] = ema12 - ema26
    out["macd"] = out["dif"].ewm(span=9, adjust=False).mean()
    out["osc"] = out["dif"] - out["macd"]
    return out
