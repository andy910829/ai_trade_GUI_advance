import pandas as pd
import pandas_ta as ta
from binance_api import BinanceAPI, BinanceAPIError # Assuming binance_api.py is in the same directory or accessible
from datetime import datetime
from loguru import logger
from typing import List, Dict, Optional
import re
import sys

class TechnicalIndicators:
    """Calculates various technical indicators for a given symbol and timeframe."""

    def __init__(self, binance_api_instance: BinanceAPI):
        """
        Initializes the TechnicalIndicators class.

        Args:
            binance_api_instance (BinanceAPI): An existing BinanceAPI instance.
        """
        if not binance_api_instance:
            raise ValueError("A BinanceAPI instance is required.")
        self.binance = binance_api_instance
        self.df = None # To store the DataFrame with indicators
        if not ta:
            logger.warning("Pandas TA is not installed. Indicator calculation will be skipped.")

    @staticmethod
    def _map_time_frame(descriptive_time_frame: str) -> str:
        """Maps descriptive timeframes like '5分鐘' to Binance API intervals like '5m'."""
        mapping = {
            '1分鐘': '1m', '1m': '1m',
            '3分鐘': '3m', '3m': '3m',
            '5分鐘': '5m', '5m': '5m',
            '15分鐘': '15m', '15m': '15m',
            '30分鐘': '30m', '30m': '30m',
            '1小時': '1h', '1h': '1h',
            '2小時': '2h', '2h': '2h',
            '4小時': '4h', '4h': '4h',
            '6小時': '6h', '6h': '6h',
            '8小時': '8h', '8h': '8h',
            '12小時': '12h', '12h': '12h',
            '1天': '1d', '1d': '1d',
            '3天': '3d', '3d': '3d',
            '1週': '1w', '1w': '1w',
            '1個月': '1M', '1M': '1M'
        }
        mapped_value = mapping.get(descriptive_time_frame)
        if not mapped_value:
            # Log or raise error for unmapped timeframe
            print(f"Warning: Unmapped descriptive time frame: {descriptive_time_frame}. Using original value.")
            return descriptive_time_frame
        return mapping.get(descriptive_time_frame, descriptive_time_frame) # Return mapped value or original if not found

    def _convert_klines_to_dataframe(self, klines_list: List[List]) -> pd.DataFrame:
        """將從幣安 API 獲取的 K 線列表轉換為標準格式的 DataFrame。"""
        if not klines_list:
            return pd.DataFrame()
            
        kline_full_columns = [
            'time', 'open', 'high', 'low', 'close', 'volume',
            'close_time', 'quote_asset_volume', 'number_of_trades',
            'taker_buy_base_asset_volume', 'taker_buy_quote_asset_volume', 'ignore'
        ]
        kline_needed_columns = ['time', 'open', 'high', 'low', 'close', 'volume']
        
        try:
            if len(klines_list[0]) == 12:
                temp_df = pd.DataFrame(klines_list, columns=kline_full_columns)
                df = temp_df[kline_needed_columns].copy()
                
                # 轉換數據類型
                df['time'] = pd.to_datetime(df['time'], unit='ms')
                for col in kline_needed_columns[1:]:
                    if col in df.columns:
                        df[col] = pd.to_numeric(df[col])
                df.set_index('time', inplace=True) # 將時間設為索引，方便指標計算
                return df
            else:
                 logger.warning(f"K線數據列數不為 12 ({len(klines_list[0])})，無法標準轉換。")
                 return pd.DataFrame()
        except Exception as e:
            logger.error(f"轉換 K 線列表為 DataFrame 時出錯: {e}")
            return pd.DataFrame()
            
    def _calculate_indicator(self, df: pd.DataFrame, indicator_str: str) -> Optional[pd.DataFrame]:
        """根據指標字符串計算單個指標並添加到 DataFrame。"""
        if df.empty or not ta:
            return df # 如果 DataFrame 為空或未安裝 ta，直接返回
            
        # 確保索引是 DatetimeIndex
        if not isinstance(df.index, pd.DatetimeIndex):
            logger.warning("DataFrame 索引不是 DatetimeIndex，跳過指標計算。")
            return df
        
        # 解析指標字符串 (例如 'MA10', 'RSI14', 'MACD')
        parts = re.match(r"([a-zA-Z_]+)(\d+)?", indicator_str)
        if not parts:
            logger.warning(f"無法解析指標字符串: {indicator_str}")
            return df
            
        indicator_type = parts.group(1).upper()
        param = int(parts.group(2)) if parts.group(2) else None
        col_name = indicator_str # 使用原始字符串作為列名
        
        logger.debug(f"Calculating indicator: {indicator_type}, Param: {param}")
        
        try:
            # 根據類型調用 pandas_ta 方法
            # 注意：pandas_ta 會自動處理大小寫和常見名稱（如 MA/SMA）
            # 它通常返回一個 DataFrame 或 Series
            if indicator_type in ['MA', 'SMA'] and param:
                indicator_result = ta.sma(df['close'], length=param)
                if indicator_result is not None:
                     df[col_name] = indicator_result
            elif indicator_type == 'EMA' and param:
                indicator_result = ta.ema(df['close'], length=param)
                if indicator_result is not None:
                     df[col_name] = indicator_result
            elif indicator_type == 'RSI' and param:
                indicator_result = ta.rsi(df['close'], length=param)
                if indicator_result is not None:
                     df[col_name] = indicator_result
            elif indicator_type == 'MACD':
                # MACD 返回一個 DataFrame，包含 MACD, 信號線, 柱狀圖
                macd_df = ta.macd(df['close'])
                if macd_df is not None and not macd_df.empty:
                    # 提取需要的列，重命名以匹配請求 (e.g., MACD_12_26_9)
                    # 這裡簡化處理，只添加 MACD 主線
                    macd_col_name = [col for col in macd_df.columns if 'MACD_' in col][0] # 找到 MACD 主線列
                    if macd_col_name:
                        df['MACD'] = macd_df[macd_col_name]
            elif indicator_type == 'BOLL' and param:
                # 布林帶返回 DataFrame (下軌, 中軌, 上軌, 帶寬, 百分比)
                boll_df = ta.bbands(df['close'], length=param)
                if boll_df is not None and not boll_df.empty:
                     # 添加中軌、上軌、下軌
                     df[f'BBL_{param}'] = boll_df[f'BBL_{param}_2.0'] # Lower band
                     df[f'BBM_{param}'] = boll_df[f'BBM_{param}_2.0'] # Middle band (SMA)
                     df[f'BBU_{param}'] = boll_df[f'BBU_{param}_2.0'] # Upper band
            elif indicator_type == 'KDJ' and param:
                # KDJ 通常需要 high, low, close； ta.stoch 計算隨機指標 %K, %D
                stoch = ta.stoch(df['high'], df['low'], df['close'], k=param) # 假設 param 是 K 值
                if stoch is not None and not stoch.empty:
                     k_col = [col for col in stoch.columns if col.startswith('STOCHk_')][0]
                     d_col = [col for col in stoch.columns if col.startswith('STOCHd_')][0]
                     df['K'] = stoch[k_col]
                     df['D'] = stoch[d_col]
                     # J 線通常是 3*K - 2*D
                     df['J'] = 3 * df['K'] - 2 * df['D']
            elif indicator_type == 'ATR' and param:
                 indicator_result = ta.atr(df['high'], df['low'], df['close'], length=param)
                 if indicator_result is not None:
                     df[col_name] = indicator_result
            elif indicator_type == 'VOLUME':
                # 成交量已經在 DataFrame 中，無需計算
                pass
            else:
                logger.warning(f"Unsupported indicator type or parameter missing: {indicator_str}")
                
        except Exception as e:
            logger.error(f"計算指標 {indicator_str} 時出錯: {e}")
            # 不添加錯誤的列
            
        return df
        
    def get_klines_with_indicators(self, symbol: str, periods: List[str], indicators: List[str]) -> Dict[str, pd.DataFrame]:
        """獲取指定交易對、時間週期列表的 K 線數據，並計算指定的技術指標。
        
        Args:
            symbol: 交易對符號。
            periods: 時間週期字符串列表 (e.g., ['5m', '1h'])。
            indicators: 指標字符串列表 (e.g., ['MA10', 'RSI14', 'MACD'])。
            
        Returns:
            字典，鍵為時間週期，值為包含 K 線和指標數據的 DataFrame。
            如果某個週期獲取失敗或轉換失敗，對應的值會是空的 DataFrame。
        """
        results = {}
        
        for period in periods:
            logger.debug(f"Fetching klines for {symbol} - {period}...")
            klines_list = []
            try:
                # 增加 limit 以獲取足夠數據計算指標 (例如 200)
                # 注意：需要的 K 線數量取決於最長週期的指標，這裡暫定 200
                limit = 200 
                klines_list = self.binance.get_klines(symbol=symbol, interval=period, limit=limit)
            except Exception as api_err:
                logger.error(f"獲取 {symbol} - {period} K 線數據失敗: {api_err}")
                results[period] = pd.DataFrame() # 獲取失敗則為空 DF
                continue # 處理下一個週期
                
            df = self._convert_klines_to_dataframe(klines_list)
            
            if df.empty:
                logger.warning(f"轉換 {symbol} - {period} K 線數據為 DataFrame 失敗或無數據。")
                results[period] = df
                continue
                
            # 計算指標
            if indicators and ta: # 只有當有指標請求且 ta 已安裝時才計算
                logger.debug(f"Calculating indicators for {symbol} - {period}: {indicators}")
                for indicator_str in indicators:
                    df = self._calculate_indicator(df, indicator_str)
            
            # 將時間索引重置為列，以便後續在 prompt_template 中處理
            if isinstance(df.index, pd.DatetimeIndex):
                df.reset_index(inplace=True)
                
            results[period] = df
            
        return results

# --- Example Usage (optional, for testing) ---
if __name__ == '__main__':
    # 配置 logger (如果直接運行此文件)
    logger.add(sys.stderr, level="DEBUG")
    
    if not ta:
        print("Pandas TA is not installed. Cannot run example.")
        sys.exit(1)
        
    try:
        print("Initializing BinanceAPI...")
        # 創建 API 實例 (需要 api_config.txt 或環境變數)
        api = BinanceAPI() 
        print("BinanceAPI Initialized.")
        
        # 創建 TechnicalIndicators 實例
        print("Initializing TechnicalIndicators...")
        indicator_calculator = TechnicalIndicators(binance_api_instance=api)
        print("TechnicalIndicators Initialized.")
        
        # 定義要獲取的週期和指標
        symbol_to_test = 'BTCUSDT'
        periods_to_test = ['1h', '15m']
        indicators_to_test = ['MA20', 'EMA50', 'RSI14', 'MACD', 'BOLL20']
        
        print(f"Fetching klines and calculating indicators for {symbol_to_test}...")
        # 調用新方法
        results_dict = indicator_calculator.get_klines_with_indicators(
            symbol=symbol_to_test,
            periods=periods_to_test,
            indicators=indicators_to_test
        )
        print("Calculation complete.")
        
        # 打印結果
        for period, df_result in results_dict.items():
            print(f"\n--- Results for {symbol_to_test} - {period} ---")
            if not df_result.empty:
                print(f"DataFrame shape: {df_result.shape}")
                print("Last 5 rows:")
                # 轉換時間格式以便打印
                df_print = df_result.copy()
                if 'time' in df_print.columns and pd.api.types.is_datetime64_any_dtype(df_print['time']):
                     df_print['time'] = df_print['time'].dt.strftime('%Y-%m-%d %H:%M:%S')
                print(df_print.tail().to_string())
            else:
                print("Failed to get or process data for this period.")

    except BinanceAPIError as api_e:
         print(f"Binance API Error during example usage: {api_e}")
    except ImportError as imp_e:
         print(f"Import Error: {imp_e}. Make sure all libraries (pandas, pandas_ta, loguru, python-binance) are installed.")
    except Exception as e:
        print(f"An error occurred during example usage: {e}")
        import traceback
        traceback.print_exc()

# 確保導入 sys
import sys