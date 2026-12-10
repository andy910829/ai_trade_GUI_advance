"""測試共用假物件：不需要網路、不需要真實金鑰。"""

from __future__ import annotations

import pytest

from aitrade.config import Settings


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    """預設為最安全的設定：testnet + 模擬 + 不開啟交易。"""
    monkeypatch.setenv("BINANCE_TESTNET", "true")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("TRADING_ENABLED", "false")
    return Settings(_env_file=tmp_path / ".env-nonexistent", data_dir=tmp_path / "data")


class FakeBinanceClient:
    """引擎測試用的假 Binance 客戶端（記憶體狀態，不碰網路）。"""

    def __init__(self, price: float = 3000.0, balance: float = 1000.0, leverage: int = 10):
        self.price = price
        self.balance = balance
        self.leverage = leverage
        self.orders: list[dict] = []
        self.position: dict | None = None

    async def get_price(self, symbol=None) -> float:
        return self.price

    async def get_available_balance(self, asset: str = "USDT") -> float:
        return self.balance

    async def get_position_info(self, symbol=None) -> list[dict]:
        if self.position is None:
            return [{"symbol": symbol or "ETHUSDT", "leverage": str(self.leverage), "positionAmt": "0"}]
        return [self.position]

    async def get_quantity_precision(self, symbol: str) -> int:
        return 3

    async def get_min_quantity(self, symbol: str) -> float:
        return 0.001

    async def create_futures_order(self, *, side, order_type, quantity, symbol=None, **kwargs):
        order = {
            "orderId": len(self.orders) + 1,
            "status": "FILLED",
            "side": side,
            "type": order_type,
            "origQty": str(quantity),
        }
        self.orders.append(order)
        return order

    async def create_stop_loss_order(self, side, quantity, stop_price, symbol=None):
        return await self.create_futures_order(
            side=side, order_type="STOP_MARKET", quantity=quantity, symbol=symbol, stop_price=stop_price
        )

    async def create_take_profit_order(self, side, quantity, stop_price, symbol=None):
        return await self.create_futures_order(
            side=side, order_type="TAKE_PROFIT_MARKET", quantity=quantity, symbol=symbol, stop_price=stop_price
        )

    async def get_open_position(self, symbol=None):
        return self.position

    async def close_position_market(self, symbol, close_percent=100.0):
        if self.position is None:
            return None
        self.position = None
        return {"orderId": 999, "status": "FILLED"}

    async def cancel_open_orders_by_type(self, symbol, order_types):
        return True


def make_klines(n: int = 300, start: float = 3000.0, seed: int = 42) -> list:
    """產生 n 根合成 K 線（12 欄，與 Binance 回傳格式相同）。"""
    import random

    rng = random.Random(seed)
    price = start
    klines = []
    ts = 1_700_000_000_000
    for i in range(n):
        open_p = price
        close_p = price * (1 + rng.uniform(-0.01, 0.01))
        high_p = max(open_p, close_p) * (1 + rng.uniform(0, 0.003))
        low_p = min(open_p, close_p) * (1 - rng.uniform(0, 0.003))
        vol = rng.uniform(10, 100)
        klines.append(
            [
                ts + i * 60_000,
                f"{open_p:.2f}",
                f"{high_p:.2f}",
                f"{low_p:.2f}",
                f"{close_p:.2f}",
                f"{vol:.2f}",
                ts + i * 60_000 + 59_999,
                "0",
                10,
                "0",
                "0",
                "0",
            ]
        )
        price = close_p
    return klines
