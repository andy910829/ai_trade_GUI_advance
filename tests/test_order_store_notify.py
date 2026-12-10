"""下單紀錄與 LINE 通知測試（不連網）。"""

from __future__ import annotations

import httpx
import pytest

from aitrade.notify import LineNotifier
from aitrade.order_store import OrderStore


def test_order_store_roundtrip(tmp_path):
    store = OrderStore(tmp_path / "data" / "order_record.json")
    assert store.load() == []
    entry = store.append({"action": "OPEN_POSITION", "symbol": "ETHUSDT", "mode": "dry-run"})
    assert entry["action"] == "OPEN_POSITION"
    assert "timestamp" in entry
    loaded = store.load()
    assert len(loaded) == 1
    assert loaded[0]["symbol"] == "ETHUSDT"
    store.append({"action": "WAIT", "symbol": "ETHUSDT"})
    assert len(store.load()) == 2


def test_order_store_corrupt_file_returns_empty(tmp_path):
    path = tmp_path / "order_record.json"
    path.write_text("{not json", encoding="utf-8")
    assert OrderStore(path).load() == []


def test_order_store_caps_records(tmp_path):
    store = OrderStore(tmp_path / "order_record.json", max_records=3)
    for i in range(5):
        store.append({"action": f"A{i}"})
    loaded = store.load()
    assert len(loaded) == 3
    assert loaded[-1]["action"] == "A4"


@pytest.mark.asyncio
async def test_notify_unconfigured_is_noop(settings):
    notifier = LineNotifier(settings)
    assert notifier.configured is False
    assert await notifier.push_message("hello") is False


@pytest.mark.asyncio
async def test_notify_posts_expected_payload(tmp_path, monkeypatch):
    from aitrade.config import Settings

    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "fake-token-for-test")
    monkeypatch.setenv("LINE_TARGET_ID", "U123-test-target")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)

    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["json"] = __import__("json").loads(request.content)
        return httpx.Response(200, json={"status": "ok"})

    transport = httpx.MockTransport(handler)
    notifier = LineNotifier(settings, client=httpx.AsyncClient(transport=transport))
    assert await notifier.push_message("測試訊息") is True
    assert seen["url"] == "https://api.line.me/v2/bot/message/push"
    assert seen["auth"] == "Bearer fake-token-for-test"
    assert seen["json"]["to"] == "U123-test-target"
    assert seen["json"]["messages"][0]["text"] == "測試訊息"


@pytest.mark.asyncio
async def test_notify_http_error_is_false(tmp_path, monkeypatch):
    from aitrade.config import Settings

    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "fake-token")
    monkeypatch.setenv("LINE_TARGET_ID", "U123")
    settings = Settings(_env_file=tmp_path / ".env-missing", data_dir=tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "unauthorized"})

    notifier = LineNotifier(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await notifier.push_message("x") is False
