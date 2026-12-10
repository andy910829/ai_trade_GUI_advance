"""技術指標計算（純 pandas / numpy，不再依賴已經停止維護的 ``pandas_ta``）。

舊版問題：
- ``import pandas_ta as ta`` 沒有防護、且 ``pandas_ta`` 根本沒寫進
  ``requirements.txt``，新環境裝完依賴直接 ImportError。
- ``if not ta:`` 永遠為 False（模組物件恆為真），所謂的「未安裝就跳過」
  從來不會發生。
- MACD / KDJ 取欄位時用 ``[0]`` 直接索引，欄位不存在就 IndexError。

新版全部指標都用 pandas / numpy 手算，公式與舊版一致：
SMA / EMA / RSI（Wilder 平滑）/ MACD（12/26/9）/ 布林帶（20, 2σ）/
KDJ（RSV 9, K/D 以 1/3 平滑，J = 3K - 2D）/ ATR（Wilder）。
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
from loguru import logger

from .binance_client import BinanceClient
from .errors import IndicatorError

KLINE_COLUMNS = [
    "time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_asset_volume",
    "number_of_trades",
    "taker_buy_base_asset_volume",
    "taker_buy_quote_asset_volume",
    "ignore",
]
KLINE_NEEDED = ["time", "open", "high", "low", "close", "volume"]

TIMEFRAME_MAP = {
    "1分鐘": "1m",
    "3分鐘": "3m",
    "5分鐘": "5m",
    "15分鐘": "15m",
    "30分鐘": "30m",
    "1小時": "1h",
    "2小時": "2h",
    "4小時": "4h",
    "6小時": "6h",
    "8小時": "8h",
    "12小時": "12h",
    "1天": "1d",
    "3天": "3d",
    "1週": "1w",
    "1個月": "1M",
}


def sma(series: pd.Series, length: int) -> pd.Series:
    return series.rolling(length).mean()


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def rsi(close: pd.Series, length: int = 14) -> pd.Series:
    """RSI（Wilder 平滑，與 pandas_ta 預設一致）。"""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / length, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / length, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    macd_line = ema(close, fast) - ema(close, slow)
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    return pd.DataFrame({"MACD": macd_line, "MACDs": signal_line, "MACDh": macd_line - signal_line})


def bollinger(close: pd.Series, length: int = 20, std: float = 2.0) -> pd.DataFrame:
    mid = sma(close, length)
    sd = close.rolling(length).std()
    return pd.DataFrame({"BBL": mid - std * sd, "BBM": mid, "BBU": mid + std * sd})


def kdj(high: pd.Series, low: pd.Series, close: pd.Series, length: int = 9) -> pd.DataFrame:
    lowest = low.rolling(length).min()
    highest = high.rolling(length).max()
    rsv = (close - lowest) / (highest - lowest).replace(0, np.nan) * 100
    k = rsv.ewm(alpha=1 / 3, adjust=False).mean()
    d = k.ewm(alpha=1 / 3, adjust=False).mean()
    return pd.DataFrame({"K": k, "D": d, "J": 3 * k - 2 * d})


def atr(high: pd.Series, low: pd.Series, close: pd.Series, length: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / length, adjust=False).mean()


def klines_to_dataframe(klines_list: list) -> pd.DataFrame:
    """Binance K 線原始 list 轉 DataFrame（time 為 index 的 DatetimeIndex）。"""
    if not klines_list:
        return pd.DataFrame()
    try:
        if len(klines_list[0]) != 12:
            logger.warning(f"K 線資料列數不為 12（{len(klines_list[0])}），無法轉換。")
            return pd.DataFrame()
        df = pd.DataFrame(klines_list, columns=KLINE_COLUMNS)[KLINE_NEEDED].copy()
        df["time"] = pd.to_datetime(df["time"], unit="ms")
        for col in KLINE_NEEDED[1:]:
            df[col] = pd.to_numeric(df[col])
        df = df.set_index("time")
        return df
    except Exception as e:
        raise IndicatorError(f"轉換 K 線為 DataFrame 失敗：{e}") from e


class TechnicalIndicators:
    """對指定交易對計算技術指標（async：K 線來自 BinanceClient）。"""

    def __init__(self, binance_client: BinanceClient):
        if not binance_client:
            raise ValueError("需要一個 BinanceClient 實例。")
        self.binance = binance_client

    @staticmethod
    def map_time_frame(descriptive: str) -> str:
        mapped = TIMEFRAME_MAP.get(descriptive)
        if not mapped:
            logger.warning(f"無法對應的時間週期：{descriptive}，直接使用原值。")
            return descriptive
        return mapped

    def calculate_indicator(self, df: pd.DataFrame, indicator_str: str) -> pd.DataFrame:
        """依指標字串（如 'MA10'、'RSI14'、'MACD'）計算並寫回 DataFrame。"""
        if df.empty:
            return df
        if not isinstance(df.index, pd.DatetimeIndex):
            logger.warning("DataFrame 索引不是 DatetimeIndex，跳過指標計算。")
            return df
        match = re.match(r"([a-zA-Z_]+)(\d+)?", indicator_str)
        if not match:
            logger.warning(f"無法解析指標字串：{indicator_str}")
            return df
        kind = match.group(1).upper()
        # 沒寫數字的指標用預設週期（舊版要求一定要寫數字，導致預設的
        # "KDJ"（ai_prompts.json）永遠算不出來，靜默缺失）。
        defaults = {"RSI": 14, "BOLL": 20, "KDJ": 9, "ATR": 14}
        param = int(match.group(2)) if match.group(2) else defaults.get(kind)
        col = indicator_str
        try:
            if kind in ("MA", "SMA") and param:
                df[col] = sma(df["close"], param)
            elif kind == "EMA" and param:
                df[col] = ema(df["close"], param)
            elif kind == "RSI" and param:
                df[col] = rsi(df["close"], param)
            elif kind == "MACD":
                result = macd(df["close"])
                df["MACD"] = result["MACD"]
                df["MACDs"] = result["MACDs"]
                df["MACDh"] = result["MACDh"]
            elif kind == "BOLL" and param:
                result = bollinger(df["close"], param)
                df[f"BBL_{param}"] = result["BBL"]
                df[f"BBM_{param}"] = result["BBM"]
                df[f"BBU_{param}"] = result["BBU"]
            elif kind == "KDJ" and param:
                result = kdj(df["high"], df["low"], df["close"], param)
                df["K"], df["D"], df["J"] = result["K"], result["D"], result["J"]
            elif kind == "ATR" and param:
                df[col] = atr(df["high"], df["low"], df["close"], param)
            elif kind == "VOLUME":
                pass  # 成交量已在 DataFrame 內
            else:
                logger.warning(f"不支援的指標或缺少參數：{indicator_str}")
        except Exception as e:
            logger.error(f"計算指標 {indicator_str} 時出錯：{e}")
        return df

    async def get_klines_with_indicators(
        self,
        symbol: str,
        periods: list[str],
        indicators: list[str],
        limit: int = 200,
    ) -> dict[str, pd.DataFrame]:
        """取多個週期的 K 線並計算指標；單一週期失敗只影響該週期。"""
        results: dict[str, pd.DataFrame] = {}
        for period in periods:
            try:
                klines = await self.binance.get_klines(symbol=symbol, interval=period, limit=limit)
            except Exception as e:
                logger.error(f"取得 {symbol} - {period} K 線失敗：{e}")
                results[period] = pd.DataFrame()
                continue
            df = klines_to_dataframe(klines)
            if df.empty:
                results[period] = df
                continue
            for indicator_str in indicators or []:
                df = self.calculate_indicator(df, indicator_str)
            if isinstance(df.index, pd.DatetimeIndex):
                df = df.reset_index()
            results[period] = df
        return results
