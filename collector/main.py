"""Collector 進入點：MIS 輪詢器 + APScheduler 收盤批次。

啟動時若 ohlcv_daily 為空，先做 120 天歷史回補（規則引擎需要至少
60 根日 K 才算得出季線）。
"""
import asyncio
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from analysis import run_signals
from collector import mis_poller
from collector.jobs import finmind, mops
from common import db, settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
log = logging.getLogger("collector")


def _symbols() -> list[str]:
    return [s for _m, s in db.watchlist_symbols()]


def daily_batch() -> None:
    """收盤批次：日 K → 籌碼 → 財報 → 公告 → 潛力訊號。"""
    symbols = _symbols()
    log.info("收盤批次開始，%d 檔", len(symbols))
    finmind.sync_stock_info()
    finmind.sync_daily_ohlcv(symbols)
    finmind.sync_institutional(symbols)
    finmind.sync_margin(symbols)
    finmind.sync_financials(symbols)
    mops.fetch_today_announcements()
    run_signals.run(symbols)
    log.info("收盤批次結束")


def bootstrap_if_empty() -> None:
    # 股票清單（查詢功能需要全市場代號/名稱）
    row = db.fetch_one("SELECT count(*) AS n FROM stocks")
    if row and row["n"] < 500:
        finmind.sync_stock_info()

    row = db.fetch_one("SELECT count(*) AS n FROM ohlcv_daily")
    if row and row["n"] == 0:
        symbols = _symbols()
        log.info("首次啟動：回補 %d 檔 120 天歷史資料", len(symbols))
        finmind.sync_daily_ohlcv(symbols, days=120)
        finmind.sync_institutional(symbols, days=30)
        finmind.sync_margin(symbols, days=30)
        finmind.sync_financials(symbols)
        mops.fetch_today_announcements()
        run_signals.run(symbols)


async def main() -> None:
    await asyncio.to_thread(bootstrap_if_empty)

    scheduler = AsyncIOScheduler(timezone=settings.TZ)
    scheduler.add_job(
        lambda: asyncio.get_event_loop().run_in_executor(None, daily_batch),
        CronTrigger(
            day_of_week="mon-fri",
            hour=settings.DAILY_BATCH_HOUR,
            minute=settings.DAILY_BATCH_MINUTE,
        ),
        id="daily_batch",
    )
    # 重大公告盤中每 10 分鐘更新（前端「即時更新中」來源）
    scheduler.add_job(
        lambda: asyncio.get_event_loop().run_in_executor(
            None, mops.fetch_today_announcements
        ),
        CronTrigger(day_of_week="mon-fri", hour="7-19", minute="*/10"),
        id="mops_intraday",
    )
    scheduler.start()
    log.info("排程啟動：收盤批次 %02d:%02d，MOPS 每 10 分鐘",
             settings.DAILY_BATCH_HOUR, settings.DAILY_BATCH_MINUTE)

    await mis_poller.poll_forever()


if __name__ == "__main__":
    asyncio.run(main())
