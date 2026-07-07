"""TWStockRadar FastAPI 後端：讀 Redis（即時）+ Postgres（歷史）。

WebSocket /ws/quotes 由單一 Redis pubsub 訂閱轉發給所有前端連線。
"""
import asyncio
import contextlib
import json
import logging

import pandas as pd
import redis.asyncio as aioredis
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect

from analysis.backtest import ma_cross_backtest
from analysis.indicators import add_indicators
from common import db, settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("backend")

app = FastAPI(title="TWStockRadar API")
redis_client: aioredis.Redis = None  # type: ignore[assignment]
ws_clients: set[WebSocket] = set()


# ---------- lifecycle ----------

@app.on_event("startup")
async def startup() -> None:
    global redis_client
    redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    asyncio.create_task(relay_quotes())


async def relay_quotes() -> None:
    """訂閱 Redis quotes_channel，轉發給所有 WebSocket 客戶端。"""
    while True:
        try:
            pubsub = redis_client.pubsub()
            await pubsub.subscribe("quotes_channel")
            async for msg in pubsub.listen():
                if msg["type"] != "message":
                    continue
                dead = set()
                for ws in ws_clients:
                    try:
                        await ws.send_text(msg["data"])
                    except Exception:
                        dead.add(ws)
                ws_clients.difference_update(dead)
        except Exception:
            log.exception("Redis pubsub 中斷，5 秒後重連")
            await asyncio.sleep(5)


@app.websocket("/ws/quotes")
async def ws_quotes(ws: WebSocket) -> None:
    await ws.accept()
    ws_clients.add(ws)
    try:
        while True:
            await ws.receive_text()  # 心跳／忽略內容
    except WebSocketDisconnect:
        pass
    finally:
        ws_clients.discard(ws)


# ---------- helpers ----------

async def _user_symbols(user: str) -> list[dict]:
    rows = await asyncio.to_thread(
        db.fetch_all,
        "SELECT symbol, market FROM watchlists WHERE user_name = %s ORDER BY added_at",
        (user,),
    )
    if not rows:
        rows = [{"symbol": s, "market": m} for m, s in settings.DEFAULT_SYMBOLS]
    return rows


async def _quotes_for(symbols: list[str]) -> list[dict]:
    if not symbols:
        return []
    raw = await redis_client.mget([f"quote:{s}" for s in symbols])
    return [json.loads(x) for x in raw if x]


# ---------- market / quotes ----------

@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/api/market")
async def market() -> dict:
    tse, otc, status, last_update = await asyncio.gather(
        redis_client.get("market:index:tse"),
        redis_client.get("market:index:otc"),
        redis_client.get("market:status"),
        redis_client.get("quotes:last_update"),
    )
    return {
        "tse_index": json.loads(tse) if tse else None,
        "otc_index": json.loads(otc) if otc else None,
        "status": status or "closed",
        "last_update": last_update,
    }


@app.get("/api/quotes")
async def quotes(user: str = "default") -> dict:
    watch = await _user_symbols(user)
    symbols = [w["symbol"] for w in watch]
    quote_list = await _quotes_for(symbols)

    signal_rows = await asyncio.to_thread(
        db.fetch_all,
        """SELECT DISTINCT ON (symbol) symbol, score, tier, method, reason
           FROM signals WHERE symbol = ANY(%s) ORDER BY symbol, date DESC""",
        (symbols,),
    )
    signal_map = {r["symbol"]: r for r in signal_rows}
    name_rows = await asyncio.to_thread(
        db.fetch_all, "SELECT symbol, name FROM stocks WHERE symbol = ANY(%s)", (symbols,)
    )
    name_map = {r["symbol"]: r["name"] for r in name_rows}

    for q in quote_list:
        sig = signal_map.get(q["symbol"])
        q["signal"] = dict(sig) if sig else None
        q["name"] = q.get("name") or name_map.get(q["symbol"], "")
    return {"user": user, "quotes": quote_list}


# ---------- watchlist ----------

@app.get("/api/watchlist/{user}")
async def get_watchlist(user: str) -> dict:
    return {"user": user, "symbols": await _user_symbols(user)}


@app.post("/api/watchlist/{user}/{symbol}")
async def add_watch(user: str, symbol: str, market: str = "tse") -> dict:
    if market not in ("tse", "otc"):
        raise HTTPException(400, "market 必須是 tse 或 otc")
    await asyncio.to_thread(
        db.execute,
        """INSERT INTO watchlists (user_name, symbol, market) VALUES (%s, %s, %s)
           ON CONFLICT (user_name, symbol) DO NOTHING""",
        (user, symbol, market),
    )
    return {"ok": True}


@app.delete("/api/watchlist/{user}/{symbol}")
async def remove_watch(user: str, symbol: str) -> dict:
    await asyncio.to_thread(
        db.execute,
        "DELETE FROM watchlists WHERE user_name = %s AND symbol = %s",
        (user, symbol),
    )
    return {"ok": True}


# ---------- 歷史 / 指標 / 籌碼 / 財報 ----------

@app.get("/api/symbols/{code}/ohlcv")
async def ohlcv(code: str, freq: str = "daily", limit: int = Query(120, le=500)) -> dict:
    if freq == "daily":
        rows = await asyncio.to_thread(
            db.fetch_all,
            """SELECT date, open, high, low, close, volume FROM ohlcv_daily
               WHERE symbol = %s ORDER BY date DESC LIMIT %s""",
            (code, limit),
        )
    elif freq == "minute":
        rows = await asyncio.to_thread(
            db.fetch_all,
            """SELECT ts, open, high, low, close, volume FROM ohlcv_minute
               WHERE symbol = %s ORDER BY ts DESC LIMIT %s""",
            (code, limit),
        )
    else:
        raise HTTPException(400, "freq 必須是 daily 或 minute")
    return {"symbol": code, "freq": freq, "bars": rows[::-1]}


@app.get("/api/symbols/{code}/indicators")
async def indicators(code: str, limit: int = Query(120, le=500)) -> dict:
    rows = await asyncio.to_thread(
        db.fetch_all,
        """SELECT date, open, high, low, close, volume FROM ohlcv_daily
           WHERE symbol = %s ORDER BY date DESC LIMIT %s""",
        (code, limit),
    )
    if not rows:
        raise HTTPException(404, "無日 K 資料")
    df = pd.DataFrame(rows[::-1]).astype(
        {"open": float, "high": float, "low": float, "close": float, "volume": float}
    )
    out = add_indicators(df)
    out["date"] = out["date"].astype(str)
    records = json.loads(out.to_json(orient="records"))
    return {"symbol": code, "bars": records}


@app.get("/api/symbols/{code}/institutional")
async def institutional(code: str, limit: int = Query(30, le=120)) -> dict:
    rows = await asyncio.to_thread(
        db.fetch_all,
        """SELECT date, foreign_net, trust_net, dealer_net FROM institutional_flows
           WHERE symbol = %s ORDER BY date DESC LIMIT %s""",
        (code, limit),
    )
    return {"symbol": code, "flows": rows[::-1]}


@app.get("/api/symbols/{code}/financials")
async def financials(code: str) -> dict:
    rows = await asyncio.to_thread(
        db.fetch_all,
        "SELECT date, kind, value FROM financials WHERE symbol = %s ORDER BY date DESC",
        (code,),
    )
    return {"symbol": code, "financials": rows}


@app.get("/api/institutional/latest")
async def institutional_latest(user: str = "default") -> dict:
    """自選股最近一個交易日的三大法人合計買賣超，供水平長條圖。"""
    watch = await _user_symbols(user)
    symbols = [w["symbol"] for w in watch]
    rows = await asyncio.to_thread(
        db.fetch_all,
        """SELECT DISTINCT ON (f.symbol) f.symbol, f.date,
                  f.foreign_net, f.trust_net, f.dealer_net,
                  COALESCE(s.name, '') AS name
           FROM institutional_flows f
           LEFT JOIN stocks s ON s.symbol = f.symbol
           WHERE f.symbol = ANY(%s)
           ORDER BY f.symbol, f.date DESC""",
        (symbols,),
    )
    return {"flows": rows}


# ---------- 潛力訊號 ----------

@app.get("/api/symbols/{code}/signal")
async def symbol_signal(code: str) -> dict:
    row = await asyncio.to_thread(
        db.fetch_one,
        """SELECT symbol, date, score, tier, method, reason, generated_at
           FROM signals WHERE symbol = %s ORDER BY date DESC LIMIT 1""",
        (code,),
    )
    if not row:
        raise HTTPException(404, "此股票目前無訊號")
    return row


@app.get("/api/signals")
async def signals(tier: str | None = None) -> dict:
    """最近一個訊號日的清單；?tier=gold 取金色訊號供雷達疊加。"""
    sql = """SELECT symbol, date, score, tier, method, reason, generated_at
             FROM signals WHERE date = (SELECT max(date) FROM signals)"""
    params: tuple = ()
    if tier:
        sql += " AND tier = %s"
        params = (tier,)
    rows = await asyncio.to_thread(db.fetch_all, sql + " ORDER BY score DESC", params)
    return {"signals": rows}


# ---------- 公告 / 回測 ----------

@app.get("/api/announcements")
async def announcements(limit: int = Query(30, le=100)) -> dict:
    rows = await asyncio.to_thread(
        db.fetch_all,
        """SELECT symbol, company, ann_date, ann_time, subject FROM announcements
           ORDER BY ann_date DESC, ann_time DESC LIMIT %s""",
        (limit,),
    )
    return {"announcements": rows}


@app.get("/api/backtest")
async def backtest(
    symbol: str, short: int = Query(5, ge=2, le=60), long: int = Query(20, ge=5, le=240)
) -> dict:
    if short >= long:
        raise HTTPException(400, "short 必須小於 long")
    rows = await asyncio.to_thread(
        db.fetch_all,
        """SELECT date, close FROM ohlcv_daily
           WHERE symbol = %s ORDER BY date ASC""",
        (symbol,),
    )
    if len(rows) < long + 5:
        raise HTTPException(404, "歷史資料不足，無法回測")
    return ma_cross_backtest(rows, short, long)
