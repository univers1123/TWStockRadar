"""重大訊息擷取。

MOPS 2025 改版後舊 ajax 端點已查無資料，改用官方 OpenAPI 的
當日重大訊息資料集（上市 t187ap04_L / 上櫃 mopsfin_t187ap04_O），
格式穩定且免爬 HTML。僅提供當日資料，需每日擷取累積。
"""
import datetime as dt
import logging

import httpx

from common import db

log = logging.getLogger("mops")

TWSE_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap04_L"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O"
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}


def _roc_to_date(roc: str) -> dt.date | None:
    """民國日期字串（1150707 或 115/07/07）轉 date。"""
    roc = (roc or "").replace("/", "").strip()
    if len(roc) != 7 or not roc.isdigit():
        return None
    return dt.date(int(roc[:3]) + 1911, int(roc[3:5]), int(roc[5:7]))


def _format_time(raw: str) -> str:
    """發言時間原始格式為不補零的 HMMSS（如 83010 = 08:30:10）。"""
    raw = (raw or "").strip()
    if raw.isdigit() and len(raw) in (5, 6):
        raw = raw.zfill(6)
        return f"{raw[:2]}:{raw[2:4]}:{raw[4:]}"
    return raw


def _get(url: str) -> list[dict]:
    try:
        resp = httpx.get(url, timeout=30, headers=HEADERS)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        log.exception("重大訊息端點失敗：%s", url)
        return []


def fetch_today_announcements() -> None:
    rows: list[tuple] = []
    for item in _get(TWSE_URL):
        date = _roc_to_date(item.get("發言日期", ""))
        if not date:
            continue
        rows.append((
            item.get("公司代號", "").strip(),
            item.get("公司名稱", "").strip(),
            date,
            _format_time(item.get("發言時間", "")),
            # TWSE 資料集的主旨欄位名尾端帶空白
            (item.get("主旨 ") or item.get("主旨") or "").strip(),
        ))
    for item in _get(TPEX_URL):
        date = _roc_to_date(item.get("發言日期", ""))
        if not date:
            continue
        rows.append((
            item.get("SecuritiesCompanyCode", "").strip(),
            item.get("CompanyName", "").strip(),
            date,
            _format_time(item.get("發言時間", "")),
            (item.get("主旨") or "").strip(),
        ))

    rows = [r for r in rows if r[4]]
    db.execute_many(
        """INSERT INTO announcements (symbol, company, ann_date, ann_time, subject)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (symbol, ann_date, ann_time, subject) DO NOTHING""",
        rows,
    )
    log.info("重大訊息：擷取 %d 筆（上市+上櫃）", len(rows))
