"""提示詞模板：沿用舊版 ``prompt_template.py`` 的行為與預設文字。

- 優先讀 ``prompt_template.txt``（使用者可自行編輯，GUI 也提供編輯對話框）；
  檔案不存在時使用內建預設模板（與舊版一字不改）。
- ``format_prompt`` 的輸出格式與舊版相同（交易資訊、K 線 JSON、歷史訂單、
  持倉、操作指令格式），所以舊的提示詞紀錄與 AI 回覆格式都能沿用。

注意：預設模板寫著「訂單將以 20 倍槓桿進行」，那只是提示詞文字；
實際槓桿上限由 ``Settings.max_leverage`` 與 ``TradingEngine`` 強制執行，
提示詞說什麼都不會讓引擎超過上限。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

DEFAULT_TEMPLATE = (
    "你是一名專注於短期波段交易的交易員，主要依據短周期K線（如5分鐘、15分鐘）捕捉入場信號，\n"
    "而將1小時及4小時K線僅作為輔助，決定持倉時間和風險管理。你的目標是在短時間週期迅速捕捉盈利機會，\n"
    "並在市場短期波動中及時出場，避免頻繁交易導致手續費過高及風險擴大。\n\n"
    "【注意事項】：\n"
    "1. 訂單將以20倍槓桿進行，請在價格最優時進場，以避免高槓桿引發過多手續費和風險擴大。\n"
    "2. 入場點位主要依據短週期K線（如5分鐘、15分鐘）的形態和成交量變化，\n"
    "   並輔以RSI、MACD、ATR、吞沒形態及十字星等技術指標進行綜合判斷；\n"
    "3. 大周期K線（1小時、4小時）僅用來確認大趨勢和市場整體方向，但不限制短期交易的入場決策。\n"
    "4. 不支持補倉或部分止盈止損操作，請在開倉時確保開倉點位風險可控。\n"
    "5. 若是當前處於盤整階段，只需簡單的在壓力位做空，支撐位做多即可。\n\n"
)

DEFAULT_KLINE_COUNT = 20


class PromptTemplate:
    def __init__(self, template_file: str | Path = "prompt_template.txt"):
        self.template_file = Path(template_file)
        self.template = self._load_template()

    def _load_template(self) -> str:
        if self.template_file.exists():
            return self.template_file.read_text(encoding="utf-8")
        return DEFAULT_TEMPLATE

    def save_template(self, template: str) -> None:
        self.template_file.write_text(template, encoding="utf-8")
        self.template = template

    def get_template(self) -> str:
        return self.template

    def format_prompt(
        self,
        symbol: str,
        current_price: float,
        kline_data: dict[str, pd.DataFrame],
        kline_counts_by_period: dict[str, int] | None = None,
        order_history: list[dict] | None = None,
        position_info: dict | None = None,
    ) -> str:
        """組裝完整提示詞（格式與舊版相同，AI 回覆格式不變）。"""
        counts = kline_counts_by_period or {}
        lines = [self.template, "\n--- 交易信息 ---"]
        lines.append(f"當前時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append(f"交易對: {symbol}")
        lines.append(f"當前價格: {current_price:.4f}")
        lines.append("\n--- 市場數據 (K線與指標) ---")

        for timeframe, df in kline_data.items():
            if df is None or df.empty:
                lines.append(f"\n**{timeframe} K線:** (無可用數據)")
                continue
            kline_count = counts.get(timeframe, DEFAULT_KLINE_COUNT)
            actual = min(kline_count, len(df))
            lines.append(f"\n**{timeframe} K線 (最近 {actual} 條):**")
            display = df.tail(actual).copy()
            if "time" in display.columns:
                if pd.api.types.is_datetime64_any_dtype(display["time"]):
                    display["time"] = display["time"].dt.strftime("%Y-%m-%d %H:%M:%S")
                elif pd.api.types.is_numeric_dtype(display["time"]):
                    try:
                        display["time"] = pd.to_datetime(display["time"], unit="ms").dt.strftime("%Y-%m-%d %H:%M:%S")
                    except Exception:
                        pass
            for col in display.select_dtypes(include=["float"]).columns:
                display[col] = display[col].round(4)
            try:
                lines.append(display.to_json(orient="records", indent=None, force_ascii=False))
            except Exception as e:
                lines.append(f"(無法格式化 {timeframe} K線數據為 JSON: {e})")
                lines.append(display.to_string())

        if order_history:
            lines.append("\n--- 歷史訂單記錄 (最近 5 條) ---")
            for order in order_history[-5:]:
                realized = float(order.get("realizedPnl", 0))
                lines.append(
                    f"- 時間: {datetime.fromtimestamp(order['time'] / 1000).strftime('%Y-%m-%d %H:%M:%S')}, "
                    f"方向: {'做多' if order['side'] == 'BUY' else '做空'}, "
                    f"價格: {float(order.get('price', order.get('avgPrice', 0))):.4f}, "
                    f"數量: {float(order['origQty']):.4f}, "
                    f"狀態: {order['status']}, 盈虧: {realized:.4f}"
                )

        if position_info:
            entry = float(position_info.get("entryPrice", 0))
            pnl = float(position_info.get("unRealizedProfit", 0))
            amount = float(position_info.get("positionAmt", 0))
            leverage = position_info.get("leverage", "N/A")
            if amount > 0:
                side = "做多"
            elif amount < 0:
                side = "做空"
                amount = abs(amount)
            else:
                side = "持平"
            lines.append("\n--- 當前持倉信息 ---")
            if side != "持平":
                lines.append(
                    f"- 方向: {side}, 開倉價: {entry:.4f}, 數量: {amount:.4f}, 未實現盈虧: {pnl:.4f}, 槓桿: {leverage}x"
                )
            else:
                lines.append("- 當前無持倉")

        lines.append("\n--- 操作指令格式 ---")
        lines.append("請根據以上信息，嚴格按照以下 JSON 格式回覆，只回覆 JSON 對象，不要包含其他文字：")
        lines.append(
            '1. 新開倉: {"action": "OPEN_POSITION", "side": "BUY" or "SELL", "quantity_percent": 0-1 (e.g., 0.5 for 50%), "stop_loss": price or null, "take_profit": price or null, "reason": "..."}'  # noqa: E501
        )
        lines.append(
            '2. 修改止損止盈: {"action": "MODIFY_SL_TP", "stop_loss": price or null, "take_profit": price or null, "reason": "..."}'  # noqa: E501
        )
        lines.append('3. 平倉: {"action": "CLOSE_POSITION", "close_percent": 0-1 (e.g., 1 for 100%), "reason": "..."}')
        lines.append('4. 保持觀望: {"action": "WAIT", "reason": "..."}')
        return "\n".join(lines)
