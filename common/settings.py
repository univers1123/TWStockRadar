"""環境變數集中讀取。所有服務共用，避免各自散落 os.environ。"""
import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://twstock:twstock_dev_password@localhost:5432/twstockradar",
)
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

FINMIND_TOKEN = os.environ.get("FINMIND_TOKEN", "")
POLL_INTERVAL_SECONDS = _int("POLL_INTERVAL_SECONDS", 7)

# "tse_2330,otc_5483" -> [("tse", "2330"), ("otc", "5483")]
DEFAULT_SYMBOLS: list[tuple[str, str]] = []
for _item in os.environ.get("DEFAULT_SYMBOLS", "tse_2330,tse_2317").split(","):
    _item = _item.strip()
    if "_" in _item:
        _m, _s = _item.split("_", 1)
        DEFAULT_SYMBOLS.append((_m, _s))
    elif _item:
        DEFAULT_SYMBOLS.append(("tse", _item))

LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "none").lower()  # none / local / api
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001")

SIGNAL_GOLD_THRESHOLD = _int("SIGNAL_GOLD_THRESHOLD", 75)
SIGNAL_WATCH_THRESHOLD = _int("SIGNAL_WATCH_THRESHOLD", 50)

DAILY_BATCH_HOUR = _int("DAILY_BATCH_HOUR", 16)
DAILY_BATCH_MINUTE = _int("DAILY_BATCH_MINUTE", 30)

TZ = "Asia/Taipei"
