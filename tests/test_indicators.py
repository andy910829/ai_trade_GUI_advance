"""技術指標測試：用合成 K 線驗證手算公式（不連網、不需金鑰）。"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from aitrade.indicators import (
    TechnicalIndicators,
    atr,
    bollinger,
    kdj,
    klines_to_dataframe,
    macd,
    rsi,
    sma,
)
from tests.conftest import FakeBinanceClient, make_klines


def test_klines_to_dataframe_shape():
    df = klines_to_dataframe(make_klines(50))
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]
    assert len(df) == 50
    assert isinstance(df.index, pd.DatetimeIndex)


def test_klines_to_dataframe_empty():
    assert klines_to_dataframe([]).empty


def test_sma_matches_manual():
    close = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    result = sma(close, 3)
    assert result.iloc[2] == pytest.approx(2.0)
    assert result.iloc[4] == pytest.approx(4.0)
    assert math.isnan(result.iloc[0])


def test_rsi_bounds():
    df = klines_to_dataframe(make_klines(300))
    values = rsi(df["close"], 14).dropna()
    assert ((values >= 0) & (values <= 100)).all()


def test_macd_columns():
    df = klines_to_dataframe(make_klines(300))
    out = macd(df["close"])
    assert set(out.columns) == {"MACD", "MACDs", "MACDh"}
    assert out["MACD"].dropna().shape[0] > 200


def test_bollinger_bands_order():
    df = klines_to_dataframe(make_klines(300))
    out = bollinger(df["close"], 20)
    valid = out.dropna()
    assert (valid["BBL"] <= valid["BBM"]).all()
    assert (valid["BBM"] <= valid["BBU"]).all()


def test_kdj_bounds():
    df = klines_to_dataframe(make_klines(300))
    out = kdj(df["high"], df["low"], df["close"], 9)
    valid = out.dropna()
    assert ((valid["K"] >= -5) & (valid["K"] <= 105)).all()
    assert ((valid["J"] >= -50) & (valid["J"] <= 150)).all()


def test_atr_positive():
    df = klines_to_dataframe(make_klines(300))
    assert (atr(df["high"], df["low"], df["close"], 14).dropna() > 0).all()


@pytest.mark.asyncio
async def test_get_klines_with_indicators():
    class _FakeClient(FakeBinanceClient):
        def __init__(self):
            super().__init__()
            self._klines = make_klines(300)

        async def get_klines(self, interval, limit=500, symbol=None):
            return self._klines[:limit]

    indicators = TechnicalIndicators(_FakeClient())
    results = await indicators.get_klines_with_indicators(
        symbol="ETHUSDT", periods=["5m", "1h"], indicators=["MA10", "RSI14", "MACD", "KDJ"]
    )
    assert set(results) == {"5m", "1h"}
    for period, df in results.items():
        assert not df.empty
        assert "MA10" in df.columns
        assert "RSI14" in df.columns
        assert "MACD" in df.columns
        assert "K" in df.columns and "J" in df.columns


def test_map_time_frame():
    assert TechnicalIndicators.map_time_frame("5分鐘") == "5m"
    assert TechnicalIndicators.map_time_frame("1小時") == "1h"
    assert TechnicalIndicators.map_time_frame("5m") == "5m"
    assert TechnicalIndicators.map_time_frame("不存在") == "不存在"
