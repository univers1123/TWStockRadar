"""潛力訊號規則引擎。

以技術指標與籌碼條件加權評分（0-100），命中的條件名稱一併回傳，
作為未接 LLM 時 reason 的組字素材。權重初版，可再調整。
"""
from dataclasses import dataclass, field

import pandas as pd

from analysis.indicators import add_indicators

INST_BUY_STREAK_DAYS = 3
VOLUME_SURGE_RATIO = 1.5
BREAKOUT_LOOKBACK = 20


@dataclass
class RuleResult:
    score: int = 0
    hits: list[str] = field(default_factory=list)


def evaluate(daily: pd.DataFrame, inst: pd.DataFrame) -> RuleResult:
    """daily：單一個股日 K（舊到新，至少 60 根較準）；
    inst：三大法人 flows（欄位 date/foreign_net/trust_net/dealer_net）。"""
    result = RuleResult()
    if len(daily) < 21:
        return result
    df = add_indicators(daily)
    last, prev = df.iloc[-1], df.iloc[-2]

    def hit(points: int, label: str) -> None:
        result.score += points
        result.hits.append(label)

    # 均線多頭排列 / 站上季線
    if (
        pd.notna(last["ma60"])
        and last["ma5"] > last["ma20"] > last["ma60"]
    ):
        hit(20, "均線多頭排列")
    if pd.notna(last["ma60"]) and last["close"] > last["ma60"]:
        hit(10, "站上季線")

    # 三大法人連續 N 日買超
    if len(inst) >= INST_BUY_STREAK_DAYS:
        recent = inst.sort_values("date").tail(INST_BUY_STREAK_DAYS)
        totals = recent["foreign_net"] + recent["trust_net"] + recent["dealer_net"]
        if (totals > 0).all():
            hit(25, f"法人連續 {INST_BUY_STREAK_DAYS} 日買超")

    # 量增 + 價格突破近期區間
    if pd.notna(last["vol_ma20"]) and last["vol_ma20"] > 0:
        vol_surge = last["volume"] >= last["vol_ma20"] * VOLUME_SURGE_RATIO
        prior_high = df["high"].iloc[-(BREAKOUT_LOOKBACK + 1):-1].max()
        breakout = last["close"] > prior_high
        if vol_surge and breakout:
            hit(25, "帶量突破近期區間")
        elif vol_surge:
            hit(10, "成交量放大")

    # KD / MACD 黃金交叉
    if prev["k"] <= prev["d"] and last["k"] > last["d"]:
        hit(10, "KD 黃金交叉")
    if prev["dif"] <= prev["macd"] and last["dif"] > last["macd"]:
        hit(10, "MACD 黃金交叉")

    result.score = min(result.score, 100)
    return result


def default_reason(hits: list[str]) -> str:
    """未接 LLM 或 LLM 失敗時的固定模板，一律有值。"""
    if not hits:
        return "命中條件：無"
    return "命中條件：" + "、".join(hits)
