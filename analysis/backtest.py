"""簡易向量化回測（v1）：均線黃金交叉進場、死亡交叉出場。

先用 pandas 實作滿足 M4「回測模組可輸出績效曲線」；策略庫擴充時
再評估換 backtrader / vectorbt。
"""
import pandas as pd


def ma_cross_backtest(rows: list[dict], short: int, long: int) -> dict:
    df = pd.DataFrame(rows)
    df["close"] = df["close"].astype(float)
    df["ma_s"] = df["close"].rolling(short).mean()
    df["ma_l"] = df["close"].rolling(long).mean()
    # 訊號隔日生效，避免用到當日收盤的未來資訊
    df["position"] = (df["ma_s"] > df["ma_l"]).astype(int).shift(1).fillna(0)
    df["ret"] = df["close"].pct_change().fillna(0)
    df["strategy_ret"] = df["ret"] * df["position"]
    df["equity"] = (1 + df["strategy_ret"]).cumprod()
    df["buy_hold"] = (1 + df["ret"]).cumprod()

    total_return = float(df["equity"].iloc[-1] - 1)
    bh_return = float(df["buy_hold"].iloc[-1] - 1)
    running_max = df["equity"].cummax()
    max_drawdown = float(((df["equity"] - running_max) / running_max).min())
    trades = int((df["position"].diff() == 1).sum())

    return {
        "params": {"short": short, "long": long},
        "stats": {
            "total_return": round(total_return, 4),
            "buy_hold_return": round(bh_return, 4),
            "max_drawdown": round(max_drawdown, 4),
            "trades": trades,
            "days": len(df),
        },
        "equity_curve": [
            {"date": str(d), "equity": round(float(e), 4), "buy_hold": round(float(b), 4)}
            for d, e, b in zip(df["date"], df["equity"], df["buy_hold"])
        ],
    }
