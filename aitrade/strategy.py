"""策略迴圈：每 N 秒跑一次「行情 → 指標 → 提示詞 → Gemini → 解析 → 執行」。

對應舊版 ``trading_ui_tk.py`` 的 ``run_strategy_cycle``，差異：
- 全 async：Binance、Gemini 呼叫都不阻塞 UI 執行緒；UI 用背景執行緒跑
  ``asyncio.run(runner.run_forever(...))``。
- 每個步驟失敗只影響當次循環（記錄後繼續），不再讓一次例外殺掉整個執行緒。
- 提示詞會存檔到 ``<data_dir>/prompts/prompt_<SYMBOL>.txt``（不再寫 repo 根目錄）。
- 執行完有動作時，可選用 LINE 推播摘要（未設定就跳過）。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from loguru import logger

from .ai_response import parse_response
from .binance_client import BinanceClient
from .config import Settings
from .gemini_client import GeminiClient
from .indicators import TechnicalIndicators
from .notify import LineNotifier
from .prompts import PromptTemplate
from .trading_engine import TradingEngine


class StrategyRunner:
    def __init__(
        self,
        settings: Settings,
        client: BinanceClient,
        indicators: TechnicalIndicators,
        gemini: GeminiClient,
        prompts: PromptTemplate,
        engine: TradingEngine,
        notifier: LineNotifier | None = None,
    ) -> None:
        self.settings = settings
        self.client = client
        self.indicators = indicators
        self.gemini = gemini
        self.prompts = prompts
        self.engine = engine
        self.notifier = notifier
        self._prompt_dir = Path(settings.data_dir) / "prompts"

    async def run_cycle(
        self,
        symbol: str,
        *,
        on_log: Callable[[str], None] | None = None,
    ) -> str:
        """跑一次策略循環，回傳人類可讀的摘要（給 UI / log 用）。"""

        def log(msg: str) -> None:
            logger.info(msg)
            if on_log:
                on_log(msg)

        log(f"===== 開始分析：{symbol} =====")
        try:
            price = await self.client.get_price(symbol)
            kline_data = await self.indicators.get_klines_with_indicators(
                symbol=symbol,
                periods=list(self.settings.kline_periods),
                indicators=list(self.settings.indicators),
            )
            order_history = await self.client.get_futures_order_history(symbol=symbol)
            position = await self.client.get_open_position(symbol)
        except Exception as e:
            msg = f"取得 {symbol} 市場資料失敗，本次跳過：{e}"
            log(msg)
            return msg

        prompt = self.prompts.format_prompt(
            symbol=symbol,
            current_price=price,
            kline_data=kline_data,
            order_history=order_history,
            position_info=position,
        )
        try:
            self._prompt_dir.mkdir(parents=True, exist_ok=True)
            (self._prompt_dir / f"prompt_{symbol}.txt").write_text(prompt, encoding="utf-8")
        except OSError as e:
            logger.warning(f"提示詞存檔失敗（不影響分析）：{e}")

        try:
            response_text = await self.gemini.ask(prompt)
        except Exception as e:
            msg = f"Gemini 呼叫失敗，本次跳過：{e}"
            log(msg)
            return msg

        action = parse_response(response_text)
        if action is None:
            msg = f"{symbol}：無法解析 AI 回覆，本次不動作"
            log(msg)
            return msg

        result = await self.engine.execute(action, symbol)
        summary = (
            f"{datetime.now().strftime('%H:%M:%S')} {symbol} "
            f"[{result.action}] {'成功' if result.ok else '失敗'}（{result.mode}）：{result.detail}"
        )
        log(summary)
        if result.ok and result.action != "WAIT" and self.notifier is not None:
            await self.notifier.push_message(f"AI 交易建議已執行\n{summary}")
        return summary

    async def run_forever(
        self,
        symbol: str,
        *,
        stop_event: asyncio.Event,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        """一直跑到 ``stop_event`` 被設定；每次循環間隔 settings.strategy_interval_seconds。"""
        interval = self.settings.strategy_interval_seconds
        logger.info(f"AI 策略已啟動：{symbol}，每 {interval} 秒執行一次（模式：{self.engine._mode()}）")
        while not stop_event.is_set():
            try:
                await self.run_cycle(symbol, on_log=on_log)
            except Exception:
                logger.exception("策略循環發生未預期錯誤，下次繼續")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
            except TimeoutError:
                continue
