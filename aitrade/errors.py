"""統一的例外階層：呼叫端只要分得出「設定問題 / 交易所問題 / AI 問題 /
下單被安全規則擋下」四種，其餘一律視為未預期錯誤。"""

from __future__ import annotations


class AITradeError(Exception):
    """本專案所有可預期錯誤的基底。"""


class ConfigError(AITradeError):
    """設定缺失或不合法（缺金鑰、實盤安全開關未確認等）。"""


class BinanceAPIError(AITradeError):
    """Binance API 呼叫失敗（包裝原始例外，保留 code / message）。"""

    def __init__(self, message: str, *, code: int | None = None):
        super().__init__(message)
        self.code = code


class AIServiceError(AITradeError):
    """Gemini / AI 服務呼叫失敗或回傳無法解析。"""


class OrderBlockedError(AITradeError):
    """訂單被安全規則擋下（未開啟交易、超過名目上限、價格不合理等）。

    這不是程式錯誤，是安全開關正常運作，呼叫端應記錄並跳過，
    不要重試。
    """


class IndicatorError(AITradeError):
    """K 線轉換或技術指標計算失敗。"""
