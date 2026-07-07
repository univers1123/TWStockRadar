"""FinMind 批次工作：日 K、三大法人、融資融券、財報、股票清單。

抓取邏輯共用 common.finmind；此模組只保留各資料集的落地。
"""
import datetime as dt
import logging

from common import db
from common.finmind import fetch, sync_daily_ohlcv  # noqa: F401（daily 供 main 直接使用）

log = logging.getLogger("finmind_jobs")


def sync_institutional(symbols: list[str], days: int = 10) -> None:
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    for sym in symbols:
        # 同日多筆（外資/投信/自營商避險與自行買賣），先彙總再落地
        per_date: dict[str, dict[str, int]] = {}
        for r in fetch("TaiwanStockInstitutionalInvestorsBuySell", sym, start):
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
            for r in fetch("TaiwanStockMarginPurchaseShortSale", sym, start)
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
            for r in fetch("TaiwanStockMonthRevenue", sym, start)
        ]
        rows += [
            (sym, r["date"], "eps_quarter", r.get("value"))
            for r in fetch("TaiwanStockFinancialStatements", sym, start)
            if r.get("type") == "EPS"
        ]
        db.execute_many(
            """INSERT INTO financials (symbol, date, kind, value)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (symbol, date, kind) DO UPDATE SET value=EXCLUDED.value""",
            rows,
        )
        log.info("財報 %s：%d 筆", sym, len(rows))


def sync_stock_info() -> None:
    """全市場股票清單（代號/名稱/市場），供查詢功能與名稱顯示。
    只收上市(twse)/上櫃(tpex)普通股票代號（4-6 碼數字）。"""
    data = fetch("TaiwanStockInfo", "", "")
    rows = [
        (r["stock_id"], r.get("stock_name", ""),
         "otc" if r.get("type") == "tpex" else "tse")
        for r in data
        if r.get("type") in ("twse", "tpex")
        and r.get("stock_id", "").isdigit() and 4 <= len(r.get("stock_id", "")) <= 6
    ]
    # 同代號可能多筆（不同產業分類），去重保留最後一筆
    dedup = {r[0]: r for r in rows}
    db.execute_many(
        """INSERT INTO stocks (symbol, name, market) VALUES (%s, %s, %s)
           ON CONFLICT (symbol) DO UPDATE SET name=EXCLUDED.name, market=EXCLUDED.market""",
        list(dedup.values()),
    )
    log.info("股票清單：%d 檔", len(dedup))
