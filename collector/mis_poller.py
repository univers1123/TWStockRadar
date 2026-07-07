"""TWSE MIS 即時報價輪詢器。

單一請求以 `|` 串接多檔查詢，盤中每 POLL_INTERVAL_SECONDS 輪詢一次，
盤外降頻至 60 秒。結果寫入 Redis 快照並 publish 給後端 WebSocket 推播，
同時在記憶體聚合 1 分鐘 K 棒落地至 Postgres。
"""
import asyncio
import datetime as dt
import json
import logging
from zoneinfo import ZoneInfo

import httpx
import redis.asyncio as aioredis

from common import db, settings

log = logging.getLogger("mis_poller")

MIS_URL = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
TAIPEI = ZoneInfo(settings.TZ)
# 大盤指數固定查詢：加權指數 / 櫃買指數
INDEX_CHANNELS = ["tse_t00.tw", "otc_o00.tw"]
OFF_HOURS_INTERVAL = 60
SYMBOL_REFRESH_INTERVAL = 20  # 自選股增刪後最慢 20 秒反映到輪詢


def _f(value) -> float | None:
    """MIS 回傳無值時為 '-'，統一轉 float 或 None。"""
    try:
        v = float(value)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def is_market_hours(now: dt.datetime) -> bool:
    if now.weekday() >= 5:
        return False
    t = now.time()
    return dt.time(8, 55) <= t <= dt.time(13, 35)


def parse_quote(item: dict) -> dict | None:
    symbol = item.get("c", "")
    if not symbol:
        return None
    prev_close = _f(item.get("y"))
    # 無成交時 z 為 '-'，退用揭示買價，再退前收
    price = _f(item.get("z")) or _f(item.get("b", "-").split("_")[0]) or prev_close
    if price is None:
        return None
    change = round(price - prev_close, 2) if prev_close else 0.0
    change_pct = round(change / prev_close * 100, 2) if prev_close else 0.0
    return {
        "symbol": symbol,
        "name": item.get("n", ""),
        "market": (item.get("ex") or "tse").lower(),
        "price": price,
        "change": change,
        "change_pct": change_pct,
        "open": _f(item.get("o")),
        "high": _f(item.get("h")),
        "low": _f(item.get("l")),
        "prev_close": prev_close,
        "volume": int(_f(item.get("v")) or 0),  # 當日累計成交量（張）
        "time": item.get("t", ""),
        "date": item.get("d", ""),
    }


class MinuteBarAggregator:
    """以輪詢快照聚合 1 分鐘 K 棒。volume 取累計量差值。"""

    def __init__(self):
        self.bars: dict[str, dict] = {}
        self.last_cum_volume: dict[str, int] = {}

    def update(self, q: dict, now: dt.datetime) -> list[tuple]:
        symbol, price = q["symbol"], q["price"]
        minute = now.replace(second=0, microsecond=0)
        flushed: list[tuple] = []
        bar = self.bars.get(symbol)
        if bar and bar["minute"] != minute:
            flushed.append((
                symbol, bar["minute"], bar["open"], bar["high"], bar["low"],
                bar["close"], bar["volume"],
            ))
            bar = None
        if bar is None:
            prev_cum = self.last_cum_volume.get(symbol, q["volume"])
            self.bars[symbol] = {
                "minute": minute, "open": price, "high": price, "low": price,
                "close": price, "volume": max(q["volume"] - prev_cum, 0),
            }
        else:
            bar["high"] = max(bar["high"], price)
            bar["low"] = min(bar["low"], price)
            bar["close"] = price
            base = self.last_cum_volume.get(symbol, 0)
            bar["volume"] = max(q["volume"] - base, bar["volume"])
        self.last_cum_volume.setdefault(symbol, q["volume"])
        if flushed:
            self.last_cum_volume[symbol] = q["volume"]
        return flushed


async def poll_forever() -> None:
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    agg = MinuteBarAggregator()
    symbols: list[tuple[str, str]] = []
    last_refresh = 0.0

    async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "Mozilla/5.0"}) as client:
        while True:
            now = dt.datetime.now(TAIPEI)
            open_now = is_market_hours(now)
            loop_t = asyncio.get_event_loop().time()
            if not symbols or loop_t - last_refresh > SYMBOL_REFRESH_INTERVAL:
                try:
                    symbols = await asyncio.to_thread(db.watchlist_symbols)
                    last_refresh = loop_t
                except Exception:
                    log.exception("讀取自選股清單失敗，沿用上一份")

            channels = INDEX_CHANNELS + [f"{m}_{s}.tw" for m, s in symbols]
            try:
                resp = await client.get(
                    MIS_URL,
                    params={"ex_ch": "|".join(channels), "json": "1", "delay": "0"},
                )
                resp.raise_for_status()
                msg_array = resp.json().get("msgArray", [])
            except Exception:
                log.exception("MIS 輪詢失敗")
                msg_array = []

            quotes, flushed_bars = [], []
            for item in msg_array:
                q = parse_quote(item)
                if not q:
                    continue
                if q["symbol"] in ("t00", "o00"):
                    await r.set(f"market:index:{q['market']}", json.dumps(q))
                else:
                    quotes.append(q)
                    await r.set(f"quote:{q['symbol']}", json.dumps(q))
                    if open_now:
                        flushed_bars.extend(agg.update(q, now))

            if quotes:
                await r.set("quotes:last_update", now.isoformat())
                await r.set("market:status", "open" if open_now else "closed")
                await r.publish("quotes_channel", json.dumps(
                    {"type": "quotes", "market_open": open_now, "quotes": quotes},
                    ensure_ascii=False,
                ))
            if flushed_bars:
                try:
                    await asyncio.to_thread(
                        db.execute_many,
                        """INSERT INTO ohlcv_minute (symbol, ts, open, high, low, close, volume)
                           VALUES (%s, %s, %s, %s, %s, %s, %s)
                           ON CONFLICT (symbol, ts) DO UPDATE SET
                             high = GREATEST(ohlcv_minute.high, EXCLUDED.high),
                             low = LEAST(ohlcv_minute.low, EXCLUDED.low),
                             close = EXCLUDED.close, volume = EXCLUDED.volume""",
                        flushed_bars,
                    )
                except Exception:
                    log.exception("寫入分鐘 K 失敗")

            await asyncio.sleep(
                settings.POLL_INTERVAL_SECONDS if open_now else OFF_HOURS_INTERVAL
            )
