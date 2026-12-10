"""Binance 期貨 API 客戶端（async，基於 ``python-binance`` 的 ``AsyncClient``）。

與舊版 ``binance_api.py`` 的差異：
- 全 async：策略迴圈不再用同步呼叫卡住 UI 執行緒。
- 支援 testnet：``BINANCE_TESTNET=true`` 時連 ``testnet.binancefuture.com``，
  預設就是 testnet；實盤要明確關掉 testnet 並通過 ``Settings`` 的安全檢查。
- 不再讀明文 ``api_config.txt``：金鑰只從環境變數 / ``.env`` 來。
- 沒有金鑰也能建立客戶端：公開行情（K 線、價格、訂單簿）不需要金鑰；
  只有帳戶 / 下單類方法要求金鑰，否則丟 ``ConfigError``。
- 修正舊版問題：
  - 補上 ``change_leverage``（舊版 Tk UI 會呼叫，但舊 ``BinanceAPI`` 根本沒有這個方法，
    一調就 AttributeError）。
  - ``get_open_positions`` 改名：舊版 ``get_open_futures_orders`` 其實回傳的是持倉，
    不是訂單，名稱會誤導。

下單方法本身不做安全判斷——安全開關在 ``trading_engine.TradingEngine``，
所有 AI 驅動的下單都必須經過引擎，禁止直接呼叫本類別下單。
"""

from __future__ import annotations

from typing import Any

from loguru import logger

from .config import Settings
from .errors import BinanceAPIError, ConfigError

try:
    from binance import AsyncClient
    from binance.exceptions import BinanceAPIException, BinanceOrderException
except ImportError as _exc:  # pragma: no cover - 依賴缺失時在 import 期就說明
    raise ImportError("缺少 python-binance，請先執行：pip install -r requirements.txt") from _exc


class BinanceClient:
    """Binance USDT 永續合約客戶端（async context manager）。"""

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any | None = None,
        default_symbol: str | None = None,
    ) -> None:
        self._settings = settings
        self._client = client  # 測試時可注入假客戶端
        self.default_symbol = default_symbol or settings.default_symbol

    async def __aenter__(self) -> BinanceClient:
        await self.connect()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # -- 連線 ------------------------------------------------------------
    async def connect(self) -> None:
        if self._client is not None:
            return
        kwargs: dict[str, Any] = {"testnet": self._settings.binance_testnet}
        if self._settings.has_binance_keys:
            kwargs["api_key"] = self._settings.binance_api_key
            kwargs["api_secret"] = self._settings.binance_api_secret
        self._client = await AsyncClient.create(**kwargs)
        mode = "testnet" if self._settings.binance_testnet else "LIVE"
        logger.info(f"Binance 客戶端已建立（{mode}，預設交易對 {self.default_symbol}）")

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None and hasattr(client, "close_connection"):
            await client.close_connection()

    def _require_client(self) -> Any:
        if self._client is None:
            raise BinanceAPIError("Binance 客戶端尚未連線，請先 await connect() 或使用 async with")
        return self._client

    def _require_keys(self) -> None:
        if not self._settings.has_binance_keys:
            raise ConfigError("此操作需要 Binance API 金鑰，請設定 BINANCE_API_KEY / BINANCE_API_SECRET。")

    @staticmethod
    def _wrap(exc: Exception, operation: str) -> BinanceAPIError:
        code = getattr(exc, "code", None)
        message = getattr(exc, "message", str(exc))
        return BinanceAPIError(f"{operation}失敗: {message}", code=code)

    def _symbol(self, symbol: str | None) -> str:
        return symbol or self.default_symbol

    # -- 公開行情（不需要金鑰）------------------------------------------
    async def get_price(self, symbol: str | None = None) -> float:
        target = self._symbol(symbol)
        try:
            ticker = await self._require_client().futures_symbol_ticker(symbol=target)
            return float(ticker["price"])
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取得 {target} 價格") from e

    async def get_ticker(self, symbol: str | None = None) -> dict:
        target = self._symbol(symbol)
        try:
            return await self._require_client().futures_ticker(symbol=target)
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取得 {target} Ticker") from e

    async def get_klines(self, interval: str, limit: int = 500, symbol: str | None = None) -> list:
        target = self._symbol(symbol)
        try:
            klines = await self._require_client().futures_klines(symbol=target, interval=interval, limit=limit)
            if not isinstance(klines, list):
                raise BinanceAPIError(f"取得 {target} {interval} K 線回傳非預期格式：{type(klines)}")
            return klines
        except BinanceAPIError:
            raise
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取得 {target} {interval} K 線") from e

    async def get_order_book(self, symbol: str | None = None, limit: int = 10) -> dict:
        target = self._symbol(symbol)
        try:
            depth = await self._require_client().futures_order_book(symbol=target, limit=limit)
            return {"bids": depth.get("bids", [])[:limit], "asks": depth.get("asks", [])[:limit]}
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取得 {target} 訂單簿") from e

    async def get_exchange_info(self) -> dict:
        try:
            return await self._require_client().futures_exchange_info()
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, "取得交易所資訊") from e

    async def get_all_symbols(self, asset_filter: str | None = "USDT") -> list[str]:
        info = await self.get_exchange_info()
        symbols = [
            s["symbol"]
            for s in info.get("symbols", [])
            if s.get("status") == "TRADING"
            and (not asset_filter or s.get("quoteAsset") == asset_filter or s.get("marginAsset") == asset_filter)
        ]
        return sorted(symbols)

    async def get_symbol_info(self, symbol: str) -> dict | None:
        info = await self.get_exchange_info()
        return next((s for s in info.get("symbols", []) if s.get("symbol") == symbol), None)

    async def _precision(self, symbol: str, key: str, default: int = 8) -> int:
        try:
            info = await self.get_symbol_info(symbol)
            return int(info.get(key, default)) if info else default
        except Exception:
            return default

    async def get_price_precision(self, symbol: str) -> int:
        return await self._precision(symbol, "pricePrecision")

    async def get_quantity_precision(self, symbol: str) -> int:
        return await self._precision(symbol, "quantityPrecision")

    async def get_min_quantity(self, symbol: str) -> float:
        """從 LOT_SIZE filter 讀最小下單量；讀不到就回傳 0（由引擎再檢查 > 0）。"""
        try:
            info = await self.get_symbol_info(symbol)
            for f in (info or {}).get("filters", []):
                if f.get("filterType") == "LOT_SIZE":
                    return float(f.get("minQty", 0))
        except Exception:
            pass
        return 0.0

    # -- 帳戶（需要金鑰）--------------------------------------------------
    async def get_futures_account_balance(self, asset: str | None = None) -> list[dict]:
        self._require_keys()
        try:
            balances = await self._require_client().futures_account_balance()
            return [b for b in balances if b.get("asset") == asset] if asset else balances
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, "取得期貨帳戶餘額") from e

    async def get_available_balance(self, asset: str = "USDT") -> float:
        balances = await self.get_futures_account_balance(asset=asset)
        if not balances:
            return 0.0
        return float(balances[0].get("availableBalance", 0))

    async def get_position_info(self, symbol: str | None = None) -> list[dict]:
        self._require_keys()
        try:
            positions = await self._require_client().futures_position_information()
            if symbol:
                return [p for p in positions if p.get("symbol") == symbol]
            return positions
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, "取得持倉資訊") from e

    async def get_open_position(self, symbol: str | None = None) -> dict | None:
        """回傳指定交易對的非零持倉（沒有持倉回傳 None）。"""
        for pos in await self.get_position_info(symbol):
            if float(pos.get("positionAmt", 0)) != 0:
                return pos
        return None

    async def get_open_positions(self, symbol: str | None = None) -> list[dict]:
        """回傳非零持倉列表。

        舊版把這個方法叫做 ``get_open_futures_orders``，但它回傳的是持倉
        不是訂單——新版改名，避免誤用。
        """
        positions = await self.get_position_info(symbol)
        return [p for p in positions if float(p.get("positionAmt", 0)) != 0]

    async def get_futures_order_history(self, symbol: str | None = None, limit: int = 50) -> list[dict]:
        self._require_keys()
        target = self._symbol(symbol)
        try:
            return await self._require_client().futures_get_all_orders(symbol=target, limit=limit)
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取得 {target} 訂單歷史") from e

    async def change_leverage(self, leverage: int, symbol: str | None = None) -> dict:
        """修改槓桿（舊版 UI 會呼叫，但舊 BinanceAPI 沒有這個方法）。"""
        self._require_keys()
        target = self._symbol(symbol)
        leverage = max(1, min(int(leverage), self._settings.max_leverage))
        try:
            return await self._require_client().futures_change_leverage(symbol=target, leverage=leverage)
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"修改 {target} 槓桿為 {leverage}x") from e

    # -- 下單（只應由 TradingEngine 呼叫）-------------------------------
    async def create_futures_order(
        self,
        *,
        side: str,
        order_type: str,
        quantity: float,
        symbol: str | None = None,
        price: float | None = None,
        time_in_force: str | None = None,
        stop_price: float | None = None,
        reduce_only: bool = False,
    ) -> dict:
        self._require_keys()
        target = self._symbol(symbol)
        params: dict[str, Any] = {
            "symbol": target,
            "side": side,
            "type": order_type,
            "quantity": quantity,
        }
        if price is not None and order_type in ("LIMIT", "LIMIT_MAKER"):
            precision = await self.get_price_precision(target)
            params["price"] = f"{price:.{precision}f}"
        if time_in_force is not None and order_type == "LIMIT":
            params["timeInForce"] = time_in_force
        if stop_price is not None and order_type in (
            "STOP_MARKET",
            "TAKE_PROFIT_MARKET",
            "STOP",
            "TAKE_PROFIT",
        ):
            precision = await self.get_price_precision(target)
            params["stopPrice"] = f"{stop_price:.{precision}f}"
        if reduce_only:
            params["reduceOnly"] = "true"
        try:
            logger.info(f"送出期貨訂單 {target}: {params}")
            return await self._require_client().futures_create_order(**params)
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"建立 {target} {side} {order_type} 訂單") from e

    async def create_market_order(self, side: str, quantity: float, symbol: str | None = None) -> dict:
        return await self.create_futures_order(side=side, order_type="MARKET", quantity=quantity, symbol=symbol)

    async def create_limit_order(
        self,
        side: str,
        quantity: float,
        price: float,
        symbol: str | None = None,
        time_in_force: str = "GTC",
    ) -> dict:
        return await self.create_futures_order(
            side=side,
            order_type="LIMIT",
            quantity=quantity,
            price=price,
            time_in_force=time_in_force,
            symbol=symbol,
        )

    async def create_stop_loss_order(
        self, side: str, quantity: float, stop_price: float, symbol: str | None = None
    ) -> dict:
        return await self.create_futures_order(
            side=side,
            order_type="STOP_MARKET",
            quantity=quantity,
            stop_price=stop_price,
            reduce_only=True,
            symbol=symbol,
        )

    async def create_take_profit_order(
        self, side: str, quantity: float, stop_price: float, symbol: str | None = None
    ) -> dict:
        return await self.create_futures_order(
            side=side,
            order_type="TAKE_PROFIT_MARKET",
            quantity=quantity,
            stop_price=stop_price,
            reduce_only=True,
            symbol=symbol,
        )

    async def cancel_futures_order(self, order_id: int, symbol: str | None = None) -> dict:
        self._require_keys()
        target = self._symbol(symbol)
        try:
            return await self._require_client().futures_cancel_order(symbol=target, orderId=order_id)
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取消 {target} 訂單 {order_id}") from e

    async def cancel_all_open_futures_orders(self, symbol: str | None = None) -> list[dict]:
        self._require_keys()
        target = self._symbol(symbol)
        try:
            return await self._require_client().futures_cancel_all_open_orders(symbol=target)
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取消 {target} 全部未結訂單") from e

    async def cancel_open_orders_by_type(self, symbol: str, order_types: list[str]) -> bool:
        """取消指定交易對、指定類型的未成交訂單（供修改止損止盈時使用）。"""
        if not order_types:
            return True
        wanted = {t.upper() for t in order_types}
        try:
            orders = await self._require_client().futures_get_open_orders(symbol=symbol)
        except (BinanceAPIException, BinanceOrderException) as e:
            raise self._wrap(e, f"取得 {symbol} 未成交訂單") from e
        ok = True
        for order in orders:
            if order.get("type", "").upper() in wanted:
                try:
                    await self.cancel_futures_order(int(order["orderId"]), symbol=symbol)
                except BinanceAPIError:
                    ok = False
        return ok

    async def close_position_market(self, symbol: str, close_percent: float = 100.0) -> dict | None:
        """以市價單平掉指定百分比的倉位；沒有倉位回傳 None。"""
        if not 0 < close_percent <= 100:
            raise ValueError("平倉百分比必須在 (0, 100] 之間")
        position = await self.get_open_position(symbol)
        if position is None:
            logger.info(f"{symbol} 沒有持倉，無需平倉。")
            return None
        amount = float(position.get("positionAmt", 0))
        precision = await self.get_quantity_precision(symbol)
        step = 1 / (10**precision)
        quantity = round(abs(amount) * close_percent / 100.0 / step) * step
        if quantity <= 0:
            logger.warning(f"{symbol} 算出的平倉數量太小，無法下單。")
            return None
        side = "SELL" if amount > 0 else "BUY"
        return await self.create_futures_order(
            side=side, order_type="MARKET", quantity=quantity, reduce_only=True, symbol=symbol
        )
