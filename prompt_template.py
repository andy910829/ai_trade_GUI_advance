import json
import os
from typing import Dict, List, Optional
from datetime import datetime
import pandas as pd

class PromptTemplate:
    def __init__(self, template_file: str = "prompt_template.txt"):
        self.template_file = template_file
        self.template = self._load_template()
        
    def _load_template(self) -> str:
        """載入提示詞模板"""
        if os.path.exists(self.template_file):
            with open(self.template_file, 'r', encoding='utf-8') as f:
                return f.read()
        return self._get_default_template()
    
    def _get_default_template(self) -> str:
        """獲取預設提示詞模板"""
        return (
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
    
    def save_template(self, template: str) -> None:
        """保存提示詞模板"""
        with open(self.template_file, 'w', encoding='utf-8') as f:
            f.write(template)
        self.template = template
    
    def get_template(self) -> str:
        """獲取當前提示詞模板"""
        return self.template
    
    def format_prompt(self, 
                     symbol: str,
                     current_price: float,
                     kline_data: Dict[str, pd.DataFrame],
                     kline_counts_by_period: Dict[str, int] = {},
                     order_history: Optional[List[Dict]] = None,
                     position_info: Optional[Dict] = None) -> str:
        """格式化完整的提示詞，包含市場數據、歷史訂單和持倉信息。
        
        Args:
            symbol: 交易對符號。
            current_price: 當前價格。
            kline_data: 字典，鍵為時間週期字串 (e.g., '5m', '1h')，值為包含 K 線和指標的 Pandas DataFrame。
            kline_counts_by_period: 字典，鍵為時間週期字串，值為該週期要包含的 K 線數量。
            order_history: 最近的訂單歷史記錄列表。
            position_info: 當前的持倉信息字典。

        Returns:
            格式化後的完整提示詞字符串。
        """
        DEFAULT_KLINE_COUNT = 20 # 與 UI 保持一致的預設值
        prompt_lines = []
        prompt_lines.append(self.template)
        prompt_lines.append(f"\n--- 交易信息 ---")
        prompt_lines.append(f"當前時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        prompt_lines.append(f"交易對: {symbol}")
        prompt_lines.append(f"當前價格: {current_price:.4f}") # 使用 4 位小數
        prompt_lines.append("\n--- 市場數據 (K線與指標) ---")
        
        # 修改 K 線數據格式化邏輯
        for timeframe, df in kline_data.items():
            if df is not None and not df.empty:
                # 從 kline_counts_by_period 獲取該週期的數量，若無則用預設值
                kline_count = kline_counts_by_period.get(timeframe, DEFAULT_KLINE_COUNT)
                actual_count = min(kline_count, len(df)) 
                prompt_lines.append(f"\n**{timeframe} K線 (最近 {actual_count} 條):**")
                
                # 使用獲取到的 kline_count 截取數據
                df_display = df.tail(actual_count).copy() 
                
                # 確保時間是字符串格式
                if 'time' in df_display.columns:
                     if pd.api.types.is_datetime64_any_dtype(df_display['time']):
                         df_display['time'] = df_display['time'].dt.strftime('%Y-%m-%d %H:%M:%S')
                     elif pd.api.types.is_numeric_dtype(df_display['time']):
                         try:
                             df_display['time'] = pd.to_datetime(df_display['time'], unit='ms').dt.strftime('%Y-%m-%d %H:%M:%S')
                         except Exception:
                             pass 
                
                # 格式化浮點數列
                float_cols = df_display.select_dtypes(include=['float']).columns
                for col in float_cols:
                    if any(x in col.lower() for x in ['open', 'high', 'low', 'close', 'price', 'entry', 'stop', 'take']):
                        df_display[col] = df_display[col].round(4)
                    elif any(x in col.lower() for x in ['volume', 'amount', 'qty']):
                         df_display[col] = df_display[col].round(2)
                    else: 
                        df_display[col] = df_display[col].round(2)
                        
                # 轉換為 JSON 字符串 (移除 Markdown 標記)
                try:
                    # orient='records' 生成字典列表, indent=None 輸出緊湊 JSON
                    json_kline_data = df_display.to_json(orient='records', indent=None, force_ascii=False) 
                    # 直接附加 JSON 字符串
                    prompt_lines.append(json_kline_data) 
                except Exception as json_err:
                    prompt_lines.append(f"(無法格式化 {timeframe} K線數據為 JSON: {json_err})")
                    prompt_lines.append(df_display.to_string()) # 退回純文本格式
            else:
                 prompt_lines.append(f"\n**{timeframe} K線:** (無可用數據)")
        
        # 保持歷史訂單和持倉信息的格式不變
        if order_history:
            prompt_lines.append("\n--- 歷史訂單記錄 (最近 5 條) ---")
            for order in order_history[-5:]:
                realized_pnl = float(order.get('realizedPnl', 0))
                prompt_lines.append(
                    f"- 時間: {datetime.fromtimestamp(order['time']/1000).strftime('%Y-%m-%d %H:%M:%S')}, "
                    f"方向: {'做多' if order['side'] == 'BUY' else '做空'}, "
                    f"價格: {float(order.get('price', order.get('avgPrice', 0))):.4f}, " # 兼容 avgPrice
                    f"數量: {float(order['origQty']):.4f}, "
                    f"狀態: {order['status']}, "
                    f"盈虧: {realized_pnl:.4f}"
                )
        
        if position_info:
            entry_price = float(position_info.get('entryPrice', 0))
            unrealized_pnl = float(position_info.get('unRealizedProfit', 0))
            position_amt = float(position_info.get('positionAmt', 0))
            leverage = position_info.get('leverage', 'N/A')
            side = '持平'
            if position_amt > 0:
                side = '做多'
            elif position_amt < 0:
                side = '做空'
                position_amt = abs(position_amt) # 顯示絕對值
                
            prompt_lines.append("\n--- 當前持倉信息 ---")
            if side != '持平':
                 prompt_lines.append(
                    f"- 方向: {side}, 開倉價: {entry_price:.4f}, 數量: {position_amt:.4f}, "
                    f"未實現盈虧: {unrealized_pnl:.4f}, 槓桿: {leverage}x"
                 )
            else:
                 prompt_lines.append("- 當前無持倉")
        
        # 添加回覆格式要求 (保持不變)
        prompt_lines.append("\n--- 操作指令格式 ---")
        prompt_lines.append("請根據以上信息，嚴格按照以下 JSON 格式回覆，只回覆 JSON 對象，不要包含其他文字:")
        prompt_lines.append('1. 新開倉: {"action": "OPEN_POSITION", "side": "BUY" or "SELL", "quantity_percent": 0-1 (e.g., 0.5 for 50%), "stop_loss": price or null, "take_profit": price or null, "reason": "..."}')
        prompt_lines.append('2. 修改止損止盈: {"action": "MODIFY_SL_TP", "stop_loss": price or null, "take_profit": price or null, "reason": "..."}')
        prompt_lines.append('3. 平倉: {"action": "CLOSE_POSITION", "close_percent": 0-1 (e.g., 1 for 100%), "reason": "..."}')
        prompt_lines.append('4. 保持觀望: {"action": "WAIT", "reason": "..."}')
        
        return "\n".join(prompt_lines) 