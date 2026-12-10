"""日誌設定（loguru）：主控台 + 輪替檔案，絕對不把金鑰寫進日誌。

用法：程式進入點呼叫一次 ``setup_logging(settings)`` 即可，
各模組直接 ``from loguru import logger``。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from loguru import logger

from .config import Settings

_SECRET_PATTERNS = (
    re.compile(r"(BINANCE_API_KEY\s*=\s*)[^\s\"']+"),
    re.compile(r"(BINANCE_API_SECRET\s*=\s*)[^\s\"']+"),
    re.compile(r"(GOOGLE_API_KEY\s*=\s*)[^\s\"']+"),
    re.compile(r"(GEMINI_API_KEY\s*=\s*)[^\s\"']+"),
    re.compile(r"(LINE_CHANNEL_ACCESS_TOKEN\s*=\s*)[^\s\"']+"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9+/=._-]+"),
)


def _redact(message: str) -> str:
    for pattern in _SECRET_PATTERNS:
        message = pattern.sub(r"\1***", message)
    return message


def setup_logging(settings: Settings) -> None:
    """設定 loguru：移除預設 handler，改為 console + 檔案（每天輪替、保留 7 天）。

    日誌放在 ``<data_dir>/logs/``，該目錄已列入 `.gitignore`，不會被 commit。
    """
    logger.remove()
    log_dir = Path(settings.data_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    logger.add(
        sys.stderr,
        level=settings.log_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
        filter=lambda record: _redact(record["message"]),
    )
    logger.add(
        log_dir / "aitrade.log",
        level=settings.log_level,
        rotation="00:00",
        retention="7 days",
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{line} | {message}",
        filter=lambda record: _redact(record["message"]),
    )
    logger.add(
        log_dir / "error.log",
        level="ERROR",
        rotation="00:00",
        retention="7 days",
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{line} | {message}",
        filter=lambda record: _redact(record["message"]),
    )
