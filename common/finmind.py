"""FinMind API 共用客戶端。

collector 批次與 backend（按需回補非自選股日 K）共用；
免費額度 300 req/hr（有 token 600），請求間 sleep 節流。
"""
import datetime as dt
import logging
import time

import httpx

from common import db, settings

log = logging.getLogger("finmind")

API_URL = "https://api.finmindtrade.com/api/v4/data"
REQUEST_GAP_SECONDS = 0.6


def fetch(dataset: str, stock_id: str, start_date: str) -> list[dict]:
    params = {"dataset": dataset, "data_id": stock_id, "start_date": start_date}
    if settings.FINMIND_TOKEN:
        params["token"] = settings.FINMIND_TOKEN
    try:
        resp = httpx.get(API_URL, params=params, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") != 200:
            log.warning("FinMind %s %s 回應異常: %s", dataset, stock_id, payload.get("msg"))
            return []
        return payload.get("data", [])
    except Exception:
        log.exception("FinMind %s %s 請求失敗", dataset, stock_id)
        return []
    finally:
        time.sleep(REQUEST_GAP_SECONDS)


def sync_daily_ohlcv(symbols: list[str], days: int = 10) -> None:
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    for sym in symbols:
        rows = [
            (sym, r["date"], r["open"], r["max"], r["min"], r["close"],
             int(r.get("Trading_Volume") or 0) // 1000)  # 股 -> 張
            for r in fetch("TaiwanStockPrice", sym, start)
        ]
        db.execute_many(
            """INSERT INTO ohlcv_daily (symbol, date, open, high, low, close, volume)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (symbol, date) DO UPDATE SET
                 open=EXCLUDED.open, high=EXCLUDED.high, low=EXCLUDED.low,
                 close=EXCLUDED.close, volume=EXCLUDED.volume""",
            rows,
        )
        log.info("日K %s：%d 筆", sym, len(rows))


def ensure_daily_history(symbol: str, min_rows: int = 60, days: int = 200) -> None:
    """DB 日 K 不足時按需回補（非自選股第一次看圖、切週/月 K 時觸發）。

    跳過條件：筆數已夠，或最舊資料已達回補起點附近（新上市股票
    抓不滿 min_rows 是正常的，靠 min(date) 判斷避免每次都重打 API）。"""
    row = db.fetch_one(
        "SELECT count(*) AS n, min(date) AS oldest FROM ohlcv_daily WHERE symbol = %s",
        (symbol,),
    )
    if row and row["n"] >= min_rows:
        return
    if row and row["n"] and row["oldest"]:
        cutoff = dt.date.today() - dt.timedelta(days=days - 45)
        if row["oldest"] <= cutoff:
            return
    sync_daily_ohlcv([symbol], days=days)
