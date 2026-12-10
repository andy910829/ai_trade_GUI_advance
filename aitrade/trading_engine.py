"""交易引擎：所有下單的唯一入口與安全關卡。

舊版流程是「AI 回覆 → 直接呼叫 ``create_market_order``」，
中間沒有任何檢查：實盤、20 倍槓桿、沒有名目上限、沒有確認，
AI 幻覺出一個數字就會直接成交。

新版規則（按檢查順序）：
1. ``TRADING_ENABLED=false``（預設）→ 只記錄、不下單。
2. ``DRY_RUN=true``（預設）→ 模擬下單：算出數量、寫入紀錄、回傳模擬結果，
   完全不呼叫 Binance 下單 API。
3. 實盤（testnet 或 LIVE）才真的下單，且必須先通過：
   - ``Settings.validate_for_trading()``（缺金鑰、實盤未確認就拒絕啟動）；
   - 槓桿不超過 ``MAX_LEVERAGE``；
   - 單筆名目（數量 × 價格）不超過 ``MAX_NOTIONAL_USDT``；
   - 數量大於 0 且不小於交易所最小下單量；
   - 止損 / 止盈價必須在現價 ±30% 內（擋 AI 幻覺價格）。
4. 每一筆（包含被擋下、模擬、實盤）都寫入 ``OrderStore``，方便事後對帳。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loguru import logger

from .ai_response import (
    Action,
    AIAction,
    ClosePositionAction,
    ModifySlTpAction,
    OpenPositionAction,
)
from .binance_client import BinanceClient
from .config import Settings
from .errors import BinanceAPIError, OrderBlockedError
from .order_store import OrderStore


@dataclass
class EngineResult:
    ok: bool
    mode: str  # analysis-only | dry-run | testnet | LIVE
    action: str
    detail: str = ""
    order: dict | None = None


class TradingEngine:
    """執行已驗證的 AI 動作（開倉 / 改止損止盈 / 平倉）。"""

    def __init__(
        self,
        settings: Settings,
        client: BinanceClient,
        store: OrderStore,
    ) -> None:
        self.settings = settings
        self.client = client
        self.store = store

    # -- 內部檢查 --------------------------------------------------------
    def _mode(self) -> str:
        return self.settings.trading_mode

    def _record(self, **fields: Any) -> None:
        self.store.append({"mode": self._mode(), **fields})

    def _check_sl_tp(self, price: float, stop_loss: float | None, take_profit: float | None) -> None:
        for name, value in (("stop_loss", stop_loss), ("take_profit", take_profit)):
            if value is None:
                continue
            if value <= 0:
                raise OrderBlockedError(f"{name} 價格必須大於 0（收到 {value}）")
            if abs(value - price) / price > 0.30:
                raise OrderBlockedError(f"{name} 價格 {value} 偏離現價 {price} 超過 30%，疑似 AI 幻覺，已拒絕下單")

    async def _calc_quantity(self, symbol: str, quantity_percent: float, price: float) -> float:
        balance = await self.client.get_available_balance("USDT")
        if balance <= 0:
            raise OrderBlockedError(f"USDT 可用餘額不足（{balance}），無法開倉")
        leverage = self.settings.default_leverage
        notional = balance * leverage * quantity_percent
        if notional > self.settings.max_notional_usdt:
            raise OrderBlockedError(
                f"本次開倉名目 {notional:.2f} USDT 超過上限 {self.settings.max_notional_usdt} USDT，"
                "請調高 MAX_NOTIONAL_USDT 或降低 quantity_percent"
            )
        positions = await self.client.get_position_info(symbol)
        if positions:
            try:
                leverage = int(positions[0].get("leverage") or leverage)
            except (TypeError, ValueError):
                pass
        leverage = min(leverage, self.settings.max_leverage)
        precision = await self.client.get_quantity_precision(symbol)
        step = 1 / (10**precision)
        quantity = round(balance * leverage * quantity_percent / price / step) * step
        min_qty = await self.client.get_min_quantity(symbol)
        if quantity <= 0:
            raise OrderBlockedError(f"算出的下單數量 {quantity} 無效（餘額／槓桿／百分比可能有問題）")
        if quantity < min_qty:
            raise OrderBlockedError(f"算出的下單數量 {quantity} 小於交易所最小下單量 {min_qty}")
        return quantity

    async def _place_or_simulate(
        self, *, symbol: str, side: str, order_type: str, quantity: float, **kwargs: Any
    ) -> dict | None:
        """DRY_RUN / 未開啟交易時只模擬；否則真的送單。"""
        if self.settings.dry_run or not self.settings.trading_enabled:
            simulated = {
                "simulated": True,
                "mode": self._mode(),
                "symbol": symbol,
                "side": side,
                "type": order_type,
                "quantity": quantity,
                **kwargs,
            }
            logger.info(f"[模擬下單] {simulated}")
            return simulated
        return await self.client.create_futures_order(
            side=side, order_type=order_type, quantity=quantity, symbol=symbol, **kwargs
        )

    # -- 對外入口 --------------------------------------------------------
    async def execute(self, action: AIAction, symbol: str) -> EngineResult:
        """執行一個已驗證的 AI 動作；被擋下時 ok=False，不會拋例外讓策略迴圈崩潰。"""
        try:
            if isinstance(action, OpenPositionAction):
                return await self._open_position(action, symbol)
            if isinstance(action, ModifySlTpAction):
                return await self._modify_sl_tp(action, symbol)
            if isinstance(action, ClosePositionAction):
                return await self._close_position(action, symbol)
            # WAIT
            logger.info(f"{symbol}：AI 建議觀望（{action.reason}）")
            return EngineResult(True, self._mode(), Action.WAIT, action.reason)
        except OrderBlockedError as e:
            logger.warning(f"訂單被安全規則擋下（{symbol} {action.action}）：{e}")
            self._record(action=action.action, symbol=symbol, blocked=str(e), reason=action.reason)
            return EngineResult(False, self._mode(), action.action, str(e))
        except BinanceAPIError as e:
            logger.error(f"執行 {symbol} {action.action} 時 Binance API 出錯：{e}")
            self._record(action=action.action, symbol=symbol, error=str(e), reason=action.reason)
            return EngineResult(False, self._mode(), action.action, str(e))
        except Exception as e:  # 單一動作失敗不應拖垮整個策略迴圈
            logger.exception(f"執行 {symbol} {action.action} 時未預期錯誤：{e}")
            self._record(action=action.action, symbol=symbol, error=str(e), reason=action.reason)
            return EngineResult(False, self._mode(), action.action, f"未預期錯誤：{e}")

    async def _open_position(self, action: OpenPositionAction, symbol: str) -> EngineResult:
        price = await self.client.get_price(symbol)
        self._check_sl_tp(price, action.stop_loss, action.take_profit)
        quantity = await self._calc_quantity(symbol, action.quantity_percent, price)
        order = await self._place_or_simulate(symbol=symbol, side=action.side, order_type="MARKET", quantity=quantity)
        if order is None or (isinstance(order, dict) and order.get("status") not in (None, "FILLED", "NEW")):
            detail = f"市價開倉未成交：{order}"
            logger.error(detail)
            self._record(action="OPEN_POSITION", symbol=symbol, side=action.side, quantity=quantity, error=detail)
            return EngineResult(False, self._mode(), "OPEN_POSITION", detail)
        self._record(
            action="OPEN_POSITION",
            symbol=symbol,
            side=action.side,
            quantity=quantity,
            price=price,
            order=order,
            reason=action.reason,
        )
        close_side = "SELL" if action.side == "BUY" else "BUY"
        sl_tp_ok = True
        for name, value, maker in (
            ("stop_loss", action.stop_loss, self.client.create_stop_loss_order),
            ("take_profit", action.take_profit, self.client.create_take_profit_order),
        ):
            if value is None:
                continue
            try:
                if self.settings.dry_run or not self.settings.trading_enabled:
                    logger.info(f"[模擬] 建立{name}單 {symbol} {close_side} {quantity} @ {value}")
                    self._record(
                        action=name, symbol=symbol, side=close_side, quantity=quantity, price=value, simulated=True
                    )
                else:
                    sl_order = await maker(side=close_side, quantity=quantity, stop_price=value, symbol=symbol)
                    self._record(
                        action=name, symbol=symbol, side=close_side, quantity=quantity, price=value, order=sl_order
                    )
            except Exception as e:
                logger.error(f"建立{name}單失敗（{symbol}）：{e}")
                sl_tp_ok = False
        detail = f"開倉 {action.side} {quantity} {symbol} @ {price}（{action.reason}）"
        return EngineResult(sl_tp_ok, self._mode(), "OPEN_POSITION", detail, order=order)

    async def _modify_sl_tp(self, action: ModifySlTpAction, symbol: str) -> EngineResult:
        position = await self.client.get_open_position(symbol)
        if position is None:
            return EngineResult(False, self._mode(), "MODIFY_SL_TP", f"{symbol} 沒有持倉，無法修改止損止盈")
        amount = float(position.get("positionAmt", 0))
        close_side = "SELL" if amount > 0 else "BUY"
        quantity = abs(amount)
        price = await self.client.get_price(symbol)
        self._check_sl_tp(price, action.stop_loss, action.take_profit)
        if not self.settings.dry_run and self.settings.trading_enabled:
            await self.client.cancel_open_orders_by_type(symbol, ["STOP_MARKET", "TAKE_PROFIT_MARKET"])
        ok = True
        for name, value, maker in (
            ("stop_loss", action.stop_loss, self.client.create_stop_loss_order),
            ("take_profit", action.take_profit, self.client.create_take_profit_order),
        ):
            if value is None:
                continue
            try:
                if self.settings.dry_run or not self.settings.trading_enabled:
                    logger.info(f"[模擬] 建立{name}單 {symbol} {close_side} {quantity} @ {value}")
                    self._record(
                        action=name, symbol=symbol, side=close_side, quantity=quantity, price=value, simulated=True
                    )
                else:
                    order = await maker(side=close_side, quantity=quantity, stop_price=value, symbol=symbol)
                    self._record(
                        action=name, symbol=symbol, side=close_side, quantity=quantity, price=value, order=order
                    )
            except Exception as e:
                logger.error(f"建立{name}單失敗（{symbol}）：{e}")
                ok = False
        return EngineResult(ok, self._mode(), "MODIFY_SL_TP", action.reason)

    async def _close_position(self, action: ClosePositionAction, symbol: str) -> EngineResult:
        close_percent = action.close_percent * 100.0
        if self.settings.dry_run or not self.settings.trading_enabled:
            position = await self.client.get_open_position(symbol)
            detail = f"[模擬] 平倉 {symbol} {close_percent:.0f}%（持倉：{position})"
            logger.info(detail)
            self._record(
                action="CLOSE_POSITION",
                symbol=symbol,
                close_percent=close_percent,
                simulated=True,
                reason=action.reason,
            )
            return EngineResult(True, self._mode(), "CLOSE_POSITION", detail)
        result = await self.client.close_position_market(symbol, close_percent)
        if result is None:
            return EngineResult(False, self._mode(), "CLOSE_POSITION", f"{symbol} 沒有持倉，無需平倉")
        self._record(
            action="CLOSE_POSITION", symbol=symbol, close_percent=close_percent, order=result, reason=action.reason
        )
        return EngineResult(
            True, self._mode(), "CLOSE_POSITION", f"平倉 {symbol} {close_percent:.0f}% 已送出", order=result
        )
