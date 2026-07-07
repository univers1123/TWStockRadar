"""FinMind 批次工作：日 K、三大法人、融資融券、財報。

免費額度 300 req/hr（有 token 600），自選股規模 2-10 人 × 數十檔內
足夠使用；每個請求間 sleep 節流以保守為主。
"""
import datetime as dt
import logging
import time

import httpx

from common import db, settings

log = logging.getLogger("finmind")

API_URL = "https://api.finmindtrade.com/api/v4/data"
REQUEST_GAP_SECONDS = 0.6


def _fetch(dataset: str, stock_id: str, start_date: str) -> list[dict]:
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
            for r in _fetch("TaiwanStockPrice", sym, start)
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


def sync_institutional(symbols: list[str], days: int = 10) -> None:
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    for sym in symbols:
        # 同日多筆（外資/投信/自營商避險與自行買賣），先彙總再落地
        per_date: dict[str, dict[str, int]] = {}
        for r in _fetch("TaiwanStockInstitutionalInvestorsBuySell", sym, start):
            net = int(r.get("buy") or 0) - int(r.get("sell") or 0)
            slot = per_date.setdefault(r["date"], {"foreign": 0, "trust": 0, "dealer": 0})
            name = r.get("name", "")
            if name.startswith("Foreign"):
                slot["foreign"] += net
            elif name == "Investment_Trust":
                slot["trust"] += net
            elif name.startswith("Dealer"):
                slot["dealer"] += net
        rows = [
            (sym, d, v["foreign"], v["trust"], v["dealer"])
            for d, v in per_date.items()
        ]
        db.execute_many(
            """INSERT INTO institutional_flows (symbol, date, foreign_net, trust_net, dealer_net)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (symbol, date) DO UPDATE SET
                 foreign_net=EXCLUDED.foreign_net, trust_net=EXCLUDED.trust_net,
                 dealer_net=EXCLUDED.dealer_net""",
            rows,
        )
        log.info("三大法人 %s：%d 筆", sym, len(rows))


def sync_margin(symbols: list[str], days: int = 10) -> None:
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    for sym in symbols:
        rows = [
            (sym, r["date"],
             int(r.get("MarginPurchaseTodayBalance") or 0),
             int(r.get("ShortSaleTodayBalance") or 0))
            for r in _fetch("TaiwanStockMarginPurchaseShortSale", sym, start)
        ]
        db.execute_many(
            """INSERT INTO margin_balances (symbol, date, margin_balance, short_balance)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (symbol, date) DO UPDATE SET
                 margin_balance=EXCLUDED.margin_balance,
                 short_balance=EXCLUDED.short_balance""",
            rows,
        )
        log.info("融資融券 %s：%d 筆", sym, len(rows))


def sync_financials(symbols: list[str]) -> None:
    """月營收 + 季 EPS，各抓近一年。"""
    start = (dt.date.today() - dt.timedelta(days=400)).isoformat()
    for sym in symbols:
        rows = [
            (sym, r["date"], "revenue_month", r.get("revenue"))
            for r in _fetch("TaiwanStockMonthRevenue", sym, start)
        ]
        rows += [
            (sym, r["date"], "eps_quarter", r.get("value"))
            for r in _fetch("TaiwanStockFinancialStatements", sym, start)
            if r.get("type") == "EPS"
        ]
        db.execute_many(
            """INSERT INTO financials (symbol, date, kind, value)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (symbol, date, kind) DO UPDATE SET value=EXCLUDED.value""",
            rows,
        )
        log.info("財報 %s：%d 筆", sym, len(rows))


def sync_stock_names(symbols: list[str]) -> None:
    """補股票中文名稱（前端表格用），從 TaiwanStockInfo 全量抓一次過濾。"""
    data = _fetch("TaiwanStockInfo", "", "")
    wanted = set(symbols)
    rows = [
        (r["stock_id"], r.get("stock_name", ""),
         "otc" if r.get("type") == "tpex" else "tse")
        for r in data if r.get("stock_id") in wanted
    ]
    db.execute_many(
        """INSERT INTO stocks (symbol, name, market) VALUES (%s, %s, %s)
           ON CONFLICT (symbol) DO UPDATE SET name=EXCLUDED.name, market=EXCLUDED.market""",
        rows,
    )
