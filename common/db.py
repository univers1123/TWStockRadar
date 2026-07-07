"""PostgreSQL 連線輔助（psycopg 3）。"""
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from common import settings


@contextmanager
def get_conn():
    with psycopg.connect(settings.DATABASE_URL, row_factory=dict_row) as conn:
        yield conn


def fetch_all(sql: str, params=None) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(sql, params or ()).fetchall()


def fetch_one(sql: str, params=None) -> dict | None:
    with get_conn() as conn:
        return conn.execute(sql, params or ()).fetchone()


def execute(sql: str, params=None) -> None:
    with get_conn() as conn:
        conn.execute(sql, params or ())


def execute_many(sql: str, rows: list[tuple]) -> None:
    if not rows:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.executemany(sql, rows)


def watchlist_symbols() -> list[tuple[str, str]]:
    """所有使用者自選股聯集 + 預設清單，回傳 [(market, symbol)]。"""
    rows = fetch_all("SELECT DISTINCT market, symbol FROM watchlists")
    seen = {(r["market"], r["symbol"]) for r in rows}
    seen.update(settings.DEFAULT_SYMBOLS)
    return sorted(seen, key=lambda x: (x[0], x[1]))
