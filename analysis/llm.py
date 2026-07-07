"""選配 LLM 說明產生器。

LLM_PROVIDER=none（預設）不呼叫任何 LLM；local 走 Ollama、api 走 Anthropic。
呼叫失敗、逾時或回空值一律退回規則模板，絕不讓 reason 開天窗。
回傳 (reason, method)，method ∈ rule / llm_local / llm_api。
"""
import logging

import httpx

from analysis.rules import default_reason
from common import settings

log = logging.getLogger("signal_llm")

PROMPT_TEMPLATE = (
    "你是台股分析助手。股票 {symbol} 今日收盤 {close}，漲跌幅 {change_pct}%，"
    "潛力分數 {score}（滿分 100），命中條件：{hits}。"
    "請用繁體中文一句話（40 字內）說明為什麼值得關注，不要給投資建議、不要保證獲利。"
)


def _build_prompt(symbol: str, close: float, change_pct: float, score: int,
                  hits: list[str]) -> str:
    return PROMPT_TEMPLATE.format(
        symbol=symbol, close=close, change_pct=change_pct, score=score,
        hits="、".join(hits) if hits else "無",
    )


def _call_ollama(prompt: str) -> str:
    resp = httpx.post(
        f"{settings.OLLAMA_URL}/api/generate",
        json={"model": settings.OLLAMA_MODEL, "prompt": prompt, "stream": False},
        timeout=60,
    )
    resp.raise_for_status()
    return (resp.json().get("response") or "").strip()


def _call_anthropic(prompt: str) -> str:
    resp = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": settings.ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
        },
        json={
            "model": settings.ANTHROPIC_MODEL,
            "max_tokens": 200,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=30,
    )
    resp.raise_for_status()
    blocks = resp.json().get("content", [])
    return "".join(b.get("text", "") for b in blocks).strip()


def generate_reason(symbol: str, close: float, change_pct: float, score: int,
                    hits: list[str]) -> tuple[str, str]:
    fallback = default_reason(hits)
    provider = settings.LLM_PROVIDER
    if provider not in ("local", "api"):
        return fallback, "rule"

    prompt = _build_prompt(symbol, close, change_pct, score, hits)
    try:
        text = _call_ollama(prompt) if provider == "local" else _call_anthropic(prompt)
        if text:
            return text, "llm_local" if provider == "local" else "llm_api"
        log.warning("%s LLM 回傳空值，退回模板", symbol)
    except Exception:
        log.exception("%s LLM 呼叫失敗，退回模板", symbol)
    return fallback, "rule"
