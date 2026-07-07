"""潛力訊號批次：收盤後對監控股跑規則引擎，寫入 signals 表。

分數 ≥ SIGNAL_GOLD_THRESHOLD 標 gold（金色訊號）、≥ SIGNAL_WATCH_THRESHOLD
標 watch；低於門檻不寫入。reason 依 LLM_PROVIDER 產生，失敗退回模板。
只對初篩過門檻的候選呼叫 LLM，控制成本與時間。
"""
import logging

import pandas as pd

from analysis import llm, rules
from common import db, settings

log = logging.getLogger("run_signals")


def run(symbols: list[str]) -> None:
    generated = 0
    for sym in symbols:
        daily_rows = db.fetch_all(
            """SELECT date, open, high, low, close, volume FROM ohlcv_daily
               WHERE symbol = %s ORDER BY date DESC LIMIT 90""",
            (sym,),
        )
        if not daily_rows:
            continue
        daily = pd.DataFrame(daily_rows[::-1]).astype(
            {"open": float, "high": float, "low": float, "close": float, "volume": float}
        )
        inst_rows = db.fetch_all(
            """SELECT date, foreign_net, trust_net, dealer_net FROM institutional_flows
               WHERE symbol = %s ORDER BY date DESC LIMIT 10""",
            (sym,),
        )
        inst = pd.DataFrame(inst_rows[::-1]) if inst_rows else pd.DataFrame(
            columns=["date", "foreign_net", "trust_net", "dealer_net"]
        )

        result = rules.evaluate(daily, inst)
        if result.score < settings.SIGNAL_WATCH_THRESHOLD:
            continue
        tier = "gold" if result.score >= settings.SIGNAL_GOLD_THRESHOLD else "watch"

        last = daily.iloc[-1]
        prev_close = float(daily.iloc[-2]["close"]) if len(daily) > 1 else float(last["close"])
        change_pct = round((float(last["close"]) - prev_close) / prev_close * 100, 2) \
            if prev_close else 0.0
        reason, method = llm.generate_reason(
            sym, float(last["close"]), change_pct, result.score, result.hits
        )

        db.execute(
            """INSERT INTO signals (symbol, date, score, tier, method, reason, generated_at)
               VALUES (%s, %s, %s, %s, %s, %s, now())
               ON CONFLICT (symbol, date) DO UPDATE SET
                 score=EXCLUDED.score, tier=EXCLUDED.tier, method=EXCLUDED.method,
                 reason=EXCLUDED.reason, generated_at=now()""",
            (sym, daily_rows[0]["date"], result.score, tier, method, reason),
        )
        generated += 1
        log.info("訊號 %s：score=%d tier=%s method=%s", sym, result.score, tier, method)
    log.info("訊號批次完成：%d / %d 檔入榜", generated, len(symbols))
