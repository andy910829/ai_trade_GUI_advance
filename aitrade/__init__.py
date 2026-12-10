"""aitrade：幣安期貨 AI 交易 Agent（重構版）。

結構：
- ``config``：設定（環境變數 / .env，pydantic-settings）
- ``binance_client``：Binance 期貨 async 客戶端（支援 testnet）
- ``indicators``：技術指標（純 pandas / numpy）
- ``gemini_client``：Gemini 呼叫（google-genai SDK，async）
- ``prompts``：提示詞模板
- ``ai_response``：AI 回覆解析與驗證（pydantic）
- ``trading_engine``：下單唯一入口與安全關卡
- ``strategy``：策略迴圈（行情 → 指標 → AI → 執行）
- ``order_store``：下單紀錄（data/order_record.json）
- ``notify``：LINE 推播（環境變數設定）
- ``logging_config`` / ``errors``：日誌與例外

安全預設：testnet + 模擬下單 + 不開啟交易。
要動真錢必須明確設定 ``TRADING_ENABLED=true``、``DRY_RUN=false``，
實盤還要 ``LIVE_TRADING_CONFIRMED=true``。詳見 README。
"""

from __future__ import annotations

from .ai_response import Action, AIAction
from .binance_client import BinanceClient
from .config import Settings, load_settings
from .trading_engine import EngineResult, TradingEngine

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "AIAction",
    "Action",
    "BinanceClient",
    "EngineResult",
    "Settings",
    "TradingEngine",
    "load_settings",
]
