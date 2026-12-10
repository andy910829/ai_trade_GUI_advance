"""交易引擎安全測試：預設不能真的下單；被擋下時不拋例外、不送單。

這些測試就是重構的核心價值：舊版 AI 回覆直接變成實盤市價單，
新版必須先過 TRADING_ENABLED / DRY_RUN / 名目上限 / 價格合理性四關。
"""

from __future__ import annotations

import pytest

from aitrade.ai_response import parse_response
from aitrade.order_store import OrderStore
from aitrade.trading_engine import TradingEngine
from tests.conftest import FakeBinanceClient


def _engine(settings, client, tmp_path):
    store = OrderStore(tmp_path / "order_record.json")
    return TradingEngine(settings, client, store), store


@pytest.mark.asyncio
async def test_trading_disabled_never_places_real_order(settings, tmp_path):
    client = FakeBinanceClient(price=3000.0, balance=100.0)
    engine, store = _engine(settings, client, tmp_path)
    action = parse_response(
        '{"action": "OPEN_POSITION", "side": "BUY", "quantity_percent": 0.05, "stop_loss": 2900, "take_profit": 3200, "reason": "test"}'  # noqa: E501
    )
    result = await engine.execute(action, "ETHUSDT")
    assert result.ok is True
    assert result.mode == "analysis-only"
    assert client.orders == []  # 沒有真的下單
    assert store.load()[0]["mode"] == "analysis-only"


@pytest.mark.asyncio
async def test_dry_run_simulates_and_records(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_ENABLED", "true")
    monkeypatch.setenv("DRY_RUN", "true")
    from aitrade.config import Settings

    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    client = FakeBinanceClient(price=3000.0, balance=100.0)
    engine, store = _engine(settings, client, tmp_path)
    action = parse_response(
        '{"action": "OPEN_POSITION", "side": "SELL", "quantity_percent": 0.1, "stop_loss": 3100, "take_profit": 2800, "reason": "test"}'  # noqa: E501
    )
    result = await engine.execute(action, "ETHUSDT")
    assert result.ok is True
    assert result.mode == "dry-run"
    assert client.orders == []
    assert any(r.get("simulated") for r in store.load())


@pytest.mark.asyncio
async def test_notional_cap_blocks_oversized_order(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_ENABLED", "true")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("MAX_NOTIONAL_USDT", "100")
    from aitrade.config import Settings

    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    # 餘額 10000 USDT × 10 倍 × 50% = 5000 USDT 名目，超過 100 上限
    client = FakeBinanceClient(price=3000.0, balance=10000.0)
    engine, store = _engine(settings, client, tmp_path)
    action = parse_response('{"action": "OPEN_POSITION", "side": "BUY", "quantity_percent": 0.5, "reason": "test"}')
    result = await engine.execute(action, "ETHUSDT")
    assert result.ok is False
    assert "超過上限" in result.detail
    assert client.orders == []


@pytest.mark.asyncio
async def test_far_stop_loss_blocked(settings, tmp_path):
    client = FakeBinanceClient(price=3000.0, balance=100.0)
    engine, _ = _engine(settings, client, tmp_path)
    # 止損價 100 元，偏離現價 3000 元超過 30% → 疑似幻覺，拒絕
    action = parse_response(
        '{"action": "OPEN_POSITION", "side": "BUY", "quantity_percent": 0.1, "stop_loss": 100, "take_profit": 3200, "reason": "test"}'  # noqa: E501
    )
    result = await engine.execute(action, "ETHUSDT")
    assert result.ok is False
    assert client.orders == []


@pytest.mark.asyncio
async def test_wait_does_nothing(settings, tmp_path):
    client = FakeBinanceClient()
    engine, _ = _engine(settings, client, tmp_path)
    action = parse_response('{"action": "WAIT", "reason": "盤整觀望"}')
    result = await engine.execute(action, "ETHUSDT")
    assert result.ok is True
    assert result.action == "WAIT"
    assert client.orders == []


@pytest.mark.asyncio
async def test_close_without_position_fails_gracefully(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_ENABLED", "true")
    monkeypatch.setenv("DRY_RUN", "true")
    from aitrade.config import Settings

    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)
    client = FakeBinanceClient()
    client.position = None
    engine, _ = _engine(settings, client, tmp_path)
    action = parse_response('{"action": "CLOSE_POSITION", "close_percent": 1, "reason": "test"}')
    result = await engine.execute(action, "ETHUSDT")
    assert result.ok is True  # 模擬平倉：沒有持倉也視為成功（只記錄）
    assert client.orders == []


@pytest.mark.asyncio
async def test_modify_without_position_blocked(settings, tmp_path):
    client = FakeBinanceClient()
    client.position = None
    engine, _ = _engine(settings, client, tmp_path)
    action = parse_response('{"action": "MODIFY_SL_TP", "stop_loss": 2900, "reason": "test"}')
    result = await engine.execute(action, "ETHUSDT")
    assert result.ok is False
    assert "沒有持倉" in result.detail
