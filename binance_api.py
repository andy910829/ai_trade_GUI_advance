from binance.client import Client
from binance.enums import *
from binance.exceptions import BinanceAPIException, BinanceOrderException, BinanceRequestException
import os
from pprint import pprint
import json
from datetime import datetime, timedelta
import logging
from typing import Optional, Dict, List, Tuple, Union
from binance.helpers import round_step_size # 導入用於精度處理的輔助函數

class BinanceAPIError(Exception):
    """自定義Binance API錯誤類"""
    pass

class BinanceAPI:
    BASE_URL = 'https://fapi.binance.com'  # 使用期貨 API URL

    def __init__(self, symbol='ETHUSDT'):
        self.default_symbol = symbol # Store the default symbol
        self.client = None
        
        # 設置日誌目錄和文件
        self.log_dir = os.path.join(os.path.dirname(__file__), 'logs')
        os.makedirs(self.log_dir, exist_ok=True)
        self.log_file = os.path.join(self.log_dir, 'binance_api.log')
        self.error_log_file = os.path.join(self.log_dir, 'error.log')
        
        # 初始化日誌記錄器
        self.logger = logging.getLogger(__name__)
        self.setup_logging()
        
        self.initialize_client()
        
    def setup_logging(self):
        """設置日誌系統"""
        if not self.logger.hasHandlers():
            self.logger.setLevel(logging.INFO)
            formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
            
            # 文件 handler
            file_handler = logging.FileHandler(self.log_file, encoding='utf-8')
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(formatter)
            self.logger.addHandler(file_handler)
            
            # 錯誤文件 handler
            error_file_handler = logging.FileHandler(self.error_log_file, encoding='utf-8')
            error_file_handler.setLevel(logging.ERROR)
            error_file_handler.setFormatter(formatter)
            self.logger.addHandler(error_file_handler)

    def _log(self, message):
        """記錄一般日誌"""
        self.logger.info(message)

    def _log_error(self, error, operation="未知操作"):
        """記錄錯誤日誌"""
        error_msg = f"{operation} 操作失敗: {str(error)}"
        self.logger.error(error_msg, exc_info=True)

    def initialize_client(self):
        # 從 api_config.txt 文件中讀取 API 金鑰和密鑰
        config_file = os.path.join(os.path.dirname(__file__), 'api_config.txt')
        if not os.path.exists(config_file):
            raise BinanceAPIError("api_config.txt 文件不存在")
        
        with open(config_file, 'r') as f:
            config = {}
            for line in f:
                key, value = line.strip().split('=', 1)
                config[key] = value
        
        self.api_key = config.get('BINANCE_API_KEY')
        self.api_secret = config.get('BINANCE_API_SECRET')
        
        if not self.api_key or not self.api_secret:
            raise BinanceAPIError("API金鑰未設置或未從 api_config.txt 加載")
            
        try:
            # 移除 base_url 參數，使用預設的期貨 API URL
            self.client = Client(self.api_key, self.api_secret)
            # 設置期貨 API URL
            self.client.API_URL = self.BASE_URL
            self.client.futures_ping()
            self._log("Binance API Client 初始化成功並連接測試成功")
        except Exception as e:
            print(f"初始化 Binance Client 時發生未知錯誤: {e}")
            raise BinanceAPIError(f"初始化 Binance Client 時發生未知錯誤: {e}") from e

    def get_ticker(self, symbol: Optional[str] = None) -> Dict:
        """獲取指定交易對的最新價格資訊 (Ticker)"""
        target_symbol = symbol if symbol else self.default_symbol
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            ticker = self.client.futures_ticker(symbol=target_symbol)
            return ticker
        except (BinanceAPIException, BinanceRequestException) as e:
            self._log_error(e, f"獲取 Ticker ({target_symbol})")
            raise BinanceAPIError(f"獲取 Ticker ({target_symbol}) 失敗: {e.message}") from e
        except Exception as e:
            self._log_error(e, f"獲取 Ticker ({target_symbol})")
            raise BinanceAPIError(f"獲取 Ticker ({target_symbol}) 時發生未知錯誤: {e}") from e

    def get_price(self, symbol: Optional[str] = None) -> float:
        """獲取指定交易對的當前價格 (僅價格數字)"""
        target_symbol = symbol if symbol else self.default_symbol
        try:
            ticker = self.get_ticker(symbol=target_symbol) # Use the modified get_ticker
            return float(ticker['lastPrice'])
        except BinanceAPIError as e: 
             self._log_error(e, f"獲取價格 ({target_symbol})")
             raise # Re-raise error for upper layers
        except (KeyError, ValueError) as e:
            self._log_error(e, f"解析價格 ({target_symbol})")
            raise BinanceAPIError(f"解析價格 ({target_symbol}) 失敗: {e}") from e
        except Exception as e:
            self._log_error(e, f"獲取價格時發生未知錯誤 ({target_symbol})")
            raise BinanceAPIError(f"獲取價格時發生未知錯誤 ({target_symbol}): {e}") from e

    def get_klines(self, interval: str, limit: int = 500, symbol: Optional[str] = None) -> List:
         """獲取指定交易對和時間週期的K線數據"""
         target_symbol = symbol if symbol else self.default_symbol
         try:
             if not self.client:
                 raise BinanceAPIError("API Client 未初始化")
             klines = self.client.futures_klines(symbol=target_symbol, interval=interval, limit=limit)
             # Add basic validation
             if not isinstance(klines, list):
                 raise BinanceAPIError(f"獲取K線數據 ({target_symbol} {interval}) 返回了非預期的格式: {type(klines)}")
             return klines
         except (BinanceAPIException, BinanceRequestException) as e:
             self._log_error(e, f"獲取K線 ({target_symbol} {interval})")
             raise BinanceAPIError(f"獲取K線數據 ({target_symbol} {interval}) 失敗: {e.message}") from e
         except Exception as e:
             self._log_error(e, f"獲取K線 ({target_symbol} {interval}) 時發生未知錯誤")
             raise BinanceAPIError(f"獲取K線 ({target_symbol} {interval}) 時發生未知錯誤: {e}") from e

    def get_order_book(self, symbol: Optional[str] = None, limit: int = 10) -> Dict:
        """獲取指定交易對的訂單簿資訊"""
        target_symbol = symbol if symbol else self.default_symbol
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            # Note: get_order_book is usually from spot, futures uses futures_order_book
            depth = self.client.futures_order_book(symbol=target_symbol, limit=limit) 
            return {
                "bids": depth.get('bids', [])[:limit],
                "asks": depth.get('asks', [])[:limit]
            }
        except (BinanceAPIException, BinanceRequestException) as e:
            self._log_error(e, f"獲取訂單簿 ({target_symbol})")
            raise BinanceAPIError(f"獲取訂單簿 ({target_symbol}) 失敗: {e.message}") from e
        except Exception as e:
            self._log_error(e, f"獲取訂單簿 ({target_symbol}) 時發生未知錯誤")
            raise BinanceAPIError(f"獲取訂單簿 ({target_symbol}) 時發生未知錯誤: {e}") from e

    def get_futures_account_balance(self, asset: Optional[str] = None) -> Union[List[Dict], Dict, None]:
        """獲取期貨帳戶餘額信息，可選特定資產"""
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            balances = self.client.futures_account_balance()
            if asset:
                return [b for b in balances if b.get('asset') == asset]
            return balances
        except (BinanceAPIException, BinanceRequestException) as e:
            self._log_error(e, f"獲取期貨帳戶餘額 (Asset: {asset})")
            raise BinanceAPIError(f"獲取期貨帳戶餘額 (Asset: {asset}) 失敗: {e.message}") from e
        except Exception as e:
            self._log_error(e, f"獲取期貨帳戶餘額 (Asset: {asset}) 時發生未知錯誤")
            raise BinanceAPIError(f"獲取期貨帳戶餘額 (Asset: {asset}) 時發生未知錯誤: {e}") from e

    def get_position_info(self, symbol: Optional[str] = None) -> Union[List[Dict], Dict, None]:
        """獲取合約持倉信息。

        Args:
            symbol: 可選，指定要查詢的交易對。如果為 None，則返回所有持倉信息。

        Returns:
            如果提供了 symbol，返回包含該交易對持倉信息的字典列表 (可能為空)。
            如果未提供 symbol，返回包含所有持倉信息的字典列表。
            如果出錯，返回 None。
            注意: 幣安 API v2 positionRisk 端點返回所有持倉，需要自行過濾。
                 如果某個 symbol 沒有持倉，列表中不會包含它。
        """
        try:
            self.logger.debug(f"獲取持倉信息 (符號: {symbol or '所有'})...")
            # 使用 positionRisk 端點獲取所有持倉
            positions = self.client.futures_position_information()
            
            if symbol:
                # 過濾指定 symbol 的持倉 (positionAmt 不為 0)
                filtered_positions = [
                    pos for pos in positions 
                    if pos.get('symbol') == symbol #and float(pos.get('positionAmt', '0')) != 0
                    # 註釋掉 positionAmt 檢查，讓調用者決定如何處理零持倉信息
                ]
                self.logger.debug(f"找到 {len(filtered_positions)} 個 {symbol} 的持倉信息。")
                return filtered_positions
            else:
                # 返回所有持倉信息
                self.logger.debug(f"返回 {len(positions)} 個所有持倉信息。")
                return positions
                
        except BinanceAPIException as e:
            self.logger.error(f"獲取持倉信息時幣安 API 出錯: {e}")
            return None
        except Exception as e:
            self.logger.error(f"獲取持倉信息時發生未知錯誤: {e}")
            return None

    def get_open_futures_orders(self, symbol: Optional[str] = None) -> List[Dict]:
        """獲取指定交易對的當前未平倉合約訂單"""
        target_symbol = symbol if symbol else self.default_symbol
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            # Use futures_position_information to get positions
            positions = self.client.futures_position_information(symbol=target_symbol)
            # Filter for positions with non-zero amount
            open_positions = [p for p in positions if float(p.get('positionAmt', 0)) != 0]
            return open_positions
        except (BinanceAPIException, BinanceRequestException) as e:
            self._log_error(e, f"獲取未平倉訂單 ({target_symbol})")
            raise BinanceAPIError(f"獲取未平倉訂單 ({target_symbol}) 失敗: {e.message}") from e
        except Exception as e:
            self._log_error(e, f"獲取未平倉訂單 ({target_symbol}) 時發生未知錯誤")
            raise BinanceAPIError(f"獲取未平倉訂單 ({target_symbol}) 時發生未知錯誤: {e}") from e

    def get_futures_order_history(self, symbol: Optional[str] = None, limit: int = 50) -> List[Dict]:
        """獲取指定交易對的期貨訂單歷史記錄"""
        target_symbol = symbol if symbol else self.default_symbol
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            # Use futures_get_all_orders for history
            orders = self.client.futures_get_all_orders(symbol=target_symbol, limit=limit)
            return orders
        except (BinanceAPIException, BinanceRequestException) as e:
            self._log_error(e, f"獲取期貨訂單歷史 ({target_symbol})")
            raise BinanceAPIError(f"獲取期貨訂單歷史 ({target_symbol}) 失敗: {e.message}") from e
        except Exception as e:
            self._log_error(e, f"獲取期貨訂單歷史 ({target_symbol}) 時發生未知錯誤")
            raise BinanceAPIError(f"獲取期貨訂單歷史 ({target_symbol}) 時發生未知錯誤: {e}") from e

    def create_futures_order(self, side: str, order_type: str, quantity: float, 
                           price: Optional[float] = None, time_in_force: Optional[str] = None, 
                           stop_price: Optional[float] = None, 
                           reduce_only: bool = False, 
                           symbol: Optional[str] = None) -> Dict:
        """創建單個期貨訂單 (通用版本)"""
        target_symbol = symbol if symbol else self.default_symbol
        params = {
            'symbol': target_symbol,
            'side': side,
            'type': order_type,
            'quantity': quantity,
        }
        if price is not None and order_type in [ORDER_TYPE_LIMIT, ORDER_TYPE_LIMIT_MAKER]:
            params['price'] = f"{price:.{self.get_price_precision(target_symbol)}f}" # Format price precision
        if time_in_force is not None and order_type == ORDER_TYPE_LIMIT:
             params['timeInForce'] = time_in_force
        if stop_price is not None and order_type in [ORDER_TYPE_STOP_MARKET, ORDER_TYPE_TAKE_PROFIT_MARKET, ORDER_TYPE_STOP, ORDER_TYPE_TAKE_PROFIT]:
            params['stopPrice'] = f"{stop_price:.{self.get_price_precision(target_symbol)}f}" # Format stop price precision
        if reduce_only:
            params['reduceOnly'] = 'true'

        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            self._log(f"創建訂單參數 ({target_symbol}): {params}")
            order = self.client.futures_create_order(**params)
            self._log(f"成功創建期貨訂單 ({target_symbol}): {order}")
            return order
        except (BinanceAPIException, BinanceOrderException) as e:
            self._log_error(e, f"創建期貨訂單 ({target_symbol}, {side}, {order_type})")
            raise BinanceAPIError(f"創建期貨訂單 ({target_symbol}) 失敗: Code={e.code}, Msg={e.message}") from e
        except Exception as e:
            self._log_error(e, f"創建期貨訂單 ({target_symbol}) 時發生未知錯誤")
            raise BinanceAPIError(f"創建期貨訂單 ({target_symbol}) 時發生未知錯誤: {e}") from e

    def create_market_order(self, side: str, quantity: float, symbol: Optional[str] = None) -> Dict:
         """創建市價單"""
         return self.create_futures_order(side=side, order_type=ORDER_TYPE_MARKET, quantity=quantity, symbol=symbol)

    def create_limit_order(self, side: str, quantity: float, price: float, time_in_force: str = TIME_IN_FORCE_GTC, symbol: Optional[str] = None) -> Dict:
        """創建限價單"""
        return self.create_futures_order(side=side, order_type=ORDER_TYPE_LIMIT, quantity=quantity, price=price, time_in_force=time_in_force, symbol=symbol)

    def create_stop_loss_order(self, side: str, quantity: float, stop_price: float, reduce_only: bool = True, symbol: Optional[str] = None) -> Dict:
         """創建止損市價單 (通常用於平倉)"""
         return self.create_futures_order(side=side, order_type=ORDER_TYPE_STOP_MARKET, quantity=quantity, stop_price=stop_price, reduce_only=reduce_only, symbol=symbol)

    def create_take_profit_order(self, side: str, quantity: float, stop_price: float, reduce_only: bool = True, symbol: Optional[str] = None) -> Dict:
        """創建止盈市價單 (通常用於平倉)"""
        return self.create_futures_order(side=side, order_type=ORDER_TYPE_TAKE_PROFIT_MARKET, quantity=quantity, stop_price=stop_price, reduce_only=reduce_only, symbol=symbol)
        
    def cancel_futures_order(self, order_id: int, symbol: Optional[str] = None) -> Dict:
        """取消指定ID的期貨訂單"""
        target_symbol = symbol if symbol else self.default_symbol
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            result = self.client.futures_cancel_order(symbol=target_symbol, orderId=order_id)
            self._log(f"成功取消訂單 ({target_symbol}, ID: {order_id}): {result}")
            return result
        except (BinanceAPIException, BinanceOrderException) as e:
            # Handle specific error code for order not found (e.g., -2011) gracefully if needed
            self._log_error(e, f"取消訂單 ({target_symbol}, ID: {order_id})")
            raise BinanceAPIError(f"取消訂單 ({target_symbol}, ID: {order_id}) 失敗: Code={e.code}, Msg={e.message}") from e
        except Exception as e:
             self._log_error(e, f"取消訂單 ({target_symbol}, ID: {order_id}) 時發生未知錯誤")
             raise BinanceAPIError(f"取消訂單 ({target_symbol}, ID: {order_id}) 時發生未知錯誤: {e}") from e

    def cancel_all_open_futures_orders(self, symbol: Optional[str] = None) -> List[Dict]:
        """取消指定交易對的所有未結訂單"""
        target_symbol = symbol if symbol else self.default_symbol
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            result = self.client.futures_cancel_all_open_orders(symbol=target_symbol)
            self._log(f"成功取消所有訂單 ({target_symbol}): {result}")
            return result
        except (BinanceAPIException, BinanceOrderException) as e:
             self._log_error(e, f"取消所有訂單 ({target_symbol})")
             raise BinanceAPIError(f"取消所有訂單 ({target_symbol}) 失敗: Code={e.code}, Msg={e.message}") from e
        except Exception as e:
             self._log_error(e, f"取消所有訂單 ({target_symbol}) 時發生未知錯誤")
             raise BinanceAPIError(f"取消所有訂單 ({target_symbol}) 時發生未知錯誤: {e}") from e

    def get_exchange_info(self) -> Dict:
        """獲取交易所信息，包含交易對精度等"""
        try:
            if not self.client:
                raise BinanceAPIError("API Client 未初始化")
            info = self.client.futures_exchange_info()
            return info
        except Exception as e:
            self._log_error(e, "獲取交易所信息")
            raise BinanceAPIError(f"獲取交易所信息失敗: {e}") from e

    def get_all_symbols(self, asset_filter: Optional[str] = 'USDT') -> List[str]:
        """獲取所有交易對符號，可選按結算資產過濾 (e.g., 'USDT')"""
        symbols = []
        try:
            exchange_info = self.get_exchange_info()
            if exchange_info and 'symbols' in exchange_info:
                for item in exchange_info['symbols']:
                    # 檢查合約狀態是否為 TRADING
                    if item['status'] == 'TRADING':
                        if asset_filter:
                            # 檢查 quoteAsset 或 marginAsset 是否匹配過濾器
                            if item.get('quoteAsset') == asset_filter or item.get('marginAsset') == asset_filter:
                                symbols.append(item['symbol'])
                        else:
                            symbols.append(item['symbol'])
                # 對符號進行排序
                symbols.sort()
            else:
                self.logger.warning("無法從交易所信息中獲取符號列表。")
        except Exception as e:
            self.logger.error(f"獲取所有符號時發生錯誤: {e}")
        return symbols

    def get_symbol_info(self, symbol: str) -> Optional[Dict]:
        """獲取指定交易對的信息"""
        try:
            info = self.get_exchange_info()
            for s in info.get('symbols', []):
                if s.get('symbol') == symbol:
                    return s
            return None # Symbol not found
        except BinanceAPIError:
            raise # Propagate error
        except Exception as e:
            self._log_error(e, f"獲取交易對信息 ({symbol})")
            raise BinanceAPIError(f"獲取交易對信息 ({symbol}) 失敗: {e}") from e

    def get_price_precision(self, symbol: str) -> int:
        """獲取價格精度"""
        try:
            symbol_info = self.get_symbol_info(symbol)
            if symbol_info:
                return int(symbol_info.get('pricePrecision', 8)) # Default 8 if not found
            return 8 # Default if symbol info not found
        except Exception as e:
            self._log_error(e, f"獲取價格精度 ({symbol})")
            return 8 # Default on error
            
    def get_quantity_precision(self, symbol: str) -> int:
         """獲取數量精度"""
         try:
             symbol_info = self.get_symbol_info(symbol)
             if symbol_info:
                 return int(symbol_info.get('quantityPrecision', 8)) # Default 8 if not found
             return 8 # Default if symbol info not found
         except Exception as e:
             self._log_error(e, f"獲取數量精度 ({symbol})")
             return 8 # Default on error

    def close(self):
        """關閉客戶端連接 (如果需要)"""
        # python-binance 的 Client 沒有顯式的 close 方法來關閉 HTTP 連接
        # HTTP 連接通常由底層庫 (如 requests) 管理，會自動處理連接池和關閉
        # 如果使用了 WebSocket，則需要在此處關閉 WebSocket 連接
        self._log("BinanceAPI close method called (no explicit HTTP close needed). Ensure WebSockets are closed if used.")
        self.client = None # Help with garbage collection if needed

    def __del__(self):
        try:
            self.close()
        except Exception:
            # Ignore errors during destruction
            pass

    def cancel_all_open_orders_by_type(self, symbol: str, order_types: List[str]) -> bool:
        """取消指定交易對下特定類型的所有未成交訂單。

        Args:
            symbol: 交易對符號。
            order_types: 要取消的訂單類型列表 (e.g., ['STOP_MARKET', 'TAKE_PROFIT_MARKET'])
                         注意: 類型必須與幣安 API 定義的類型匹配。

        Returns:
            如果操作成功或沒有找到匹配的訂單則返回 True，否則返回 False。
        """
        if not order_types:
             self.logger.warning("未提供要取消的訂單類型，操作取消。")
             return True # 沒有類型=沒有訂單=成功取消？
             
        order_types_upper = [ot.upper() for ot in order_types]
        self.logger.info(f"準備取消 {symbol} 的類型為 {order_types_upper} 的未成交訂單...")
        
        try:
            open_orders = self.get_open_futures_orders(symbol=symbol)
            if not open_orders:
                self.logger.info(f"在 {symbol} 上沒有找到未成交訂單，無需取消。")
                return True
                
            cancelled_count = 0
            errors = []
            for order in open_orders:
                 order_type = order.get('type')
                 order_id = order.get('orderId')
                 if order_type and order_id and order_type.upper() in order_types_upper:
                     self.logger.debug(f"找到匹配訂單，嘗試取消 ID: {order_id} (類型: {order_type})...")
                     try:
                         cancel_result = self.cancel_futures_order(symbol=symbol, orderId=str(order_id))
                         if cancel_result: 
                              self.logger.debug(f"成功取消訂單 ID: {order_id}")
                              cancelled_count += 1
                         else:
                              # cancel_futures_order 內部應該會記錄錯誤
                              errors.append(f"取消訂單 {order_id} 失敗 (無結果返回)")
                     except Exception as cancel_e:
                          self.logger.error(f"取消訂單 ID {order_id} 時發生錯誤: {cancel_e}")
                          errors.append(f"取消訂單 {order_id} 時出錯: {cancel_e}")
            
            if errors:
                 self.logger.error(f"取消 {symbol} 訂單時遇到 {len(errors)} 個錯誤。")
                 # 即使有錯誤，只要至少取消了一個，可能也算部分成功？目前返回 False
                 return False 
            elif cancelled_count > 0:
                 self.logger.info(f"成功取消了 {cancelled_count} 個 {symbol} 的 {order_types_upper} 類型訂單。")
                 return True
            else:
                 self.logger.info(f"沒有找到需要取消的 {order_types_upper} 類型訂單 ({symbol})。")
                 return True # 沒有找到也算成功完成任務
                 
        except BinanceAPIException as e:
            self.logger.error(f"取消 {symbol} 的 {order_types_upper} 訂單時幣安 API 出錯: {e}")
            return False
        except Exception as e:
            self.logger.error(f"取消 {symbol} 的 {order_types_upper} 訂單時發生未知錯誤: {e}")
            return False

    def close_position_market(self, symbol: str, close_percent: float = 100.0) -> Optional[Dict]:
        """以市價單關閉指定交易對的部分或全部倉位。

        Args:
            symbol: 交易對符號。
            close_percent: 要關閉的倉位百分比 (0 到 100)。默認為 100.0 (全部關閉)。

        Returns:
            成功關閉訂單的字典，如果沒有倉位或出錯則返回 None。
        """
        target_symbol = symbol # 參數名改為 target_symbol 保持一致性？不，這裡用 symbol 更直觀
        self.logger.info(f"嘗試市價平倉 {target_symbol} 的 {close_percent}% 倉位...")

        if not 0 < close_percent <= 100:
            self.logger.error(f"平倉百分比 {close_percent} 無效，必須在 (0, 100] 之間。")
            raise ValueError("平倉百分比必須在 (0, 100] 之間")
            # return None # 或者返回 None?
            
        try:
            # 1. 獲取當前倉位信息
            position_info_list = self.get_position_info(symbol=target_symbol)
            if not position_info_list:
                self.logger.warning(f"在 {target_symbol} 上沒有找到持倉信息。")
                return None # 沒有倉位信息
                
            # 通常一個 symbol 只有一條持倉記錄 (合約)
            # 但 API 返回列表，我們取第一個 (如果存在)
            position_info = position_info_list[0] if position_info_list else None
            
            if not position_info or float(position_info.get('positionAmt', '0')) == 0:
                self.logger.info(f"在 {target_symbol} 上沒有持倉，無需平倉。")
                return None # 沒有持倉

            position_amt_str = position_info.get('positionAmt', '0')
            position_amt = float(position_amt_str)
            self.logger.debug(f"{target_symbol} 當前持倉量: {position_amt}")
            
            # 2. 計算平倉數量
            close_quantity_raw = abs(position_amt) * (close_percent / 100.0)
            
            # 3. 獲取數量精度並格式化
            quantity_precision = self.get_quantity_precision(target_symbol)
            step_size = 1 / (10 ** quantity_precision) # e.g., precision 3 -> step_size 0.001
            # 使用 binance.helpers.round_step_size 來處理精度
            close_quantity_formatted = round_step_size(close_quantity_raw, step_size)
            
            # Binance 對於 reduceOnly 市價單數量有最小值要求嗎？可能需要檢查
            # 如果格式化後的數量為 0 (因為原始倉位太小或百分比太小)，則無法下單
            if close_quantity_formatted == 0:
                 self.logger.warning(f"計算出的平倉數量 ({close_quantity_raw}) 對於 {target_symbol} 的精度 ({quantity_precision}) 來說太小，無法下單。")
                 return None
            
            self.logger.debug(f"計算出的平倉數量 (原始): {close_quantity_raw}, 格式化後 ({quantity_precision}位精度): {close_quantity_formatted}")
            
            # 4. 確定平倉方向
            close_side = SIDE_SELL if position_amt > 0 else SIDE_BUY
            self.logger.debug(f"平倉方向: {close_side}")
            
            # 5. 創建市價平倉訂單 (reduceOnly=True)
            self.logger.info(f"準備下達 {target_symbol} 的市價平倉訂單: Side={close_side}, Quantity={close_quantity_formatted}")
            order_result = self.create_futures_order(
                symbol=target_symbol,
                side=close_side,
                order_type=ORDER_TYPE_MARKET,
                quantity=close_quantity_formatted,
                reduce_only=True
            )
            
            self.logger.info(f"{target_symbol} 市價平倉訂單提交成功。結果: {order_result}")
            return order_result

        except (BinanceAPIException, BinanceOrderException, BinanceRequestException) as e:
            self._log_error(e, f"市價平倉 {target_symbol} ({close_percent}%) 時幣安 API 出錯")
            # raise # 或者返回 None?
            return None
        except ValueError as e:
             self.logger.error(f"市價平倉 {target_symbol} ({close_percent}%) 時值錯誤: {e}")
             return None
        except Exception as e:
            self._log_error(e, f"市價平倉 {target_symbol} ({close_percent}%) 時發生未知錯誤")
            # raise
            return None
            

# 使用範例
if __name__ == "__main__":
    file_path = 'order_record.json'
    binance = BinanceAPI(symbol='ETHUSDT')
    # print("    binance.get_price()輸出結果：")
    # print(binance.get_price())
    # print()
    # print("    binance.get_kline()輸出結果：")
    # print(binance.get_kline())
    # print()
    # print("    binance.get_order_book()輸出結果：")
    # print(binance.get_order_book())
    # print()
    # order, stop_loss_order, take_profit_order = binance.create_futures_order(SIDE_BUY,                 
    #             order_type=ORDER_TYPE_LIMIT,
    #             quantity=0.001,
    #             price=98776,
    #             time_in_force=TIME_IN_FORCE_GTC,  # Good Till Cancelled
    #             stop_loss_price=99500,
    #             take_profit_price=79020)
    # if order != None:
    #     # 儲存訂單資訊到 JSON 檔案
    #     order_info = {
    #         "main_order": order,
    #         "stop_loss_order": stop_loss_order,
    #         "take_profit_order": take_profit_order
    #     }
    #     with open(file_path, 'w', encoding='utf-8') as file:
    #         json.dump(order_info, file, indent=3)

    #     print("下訂單結果：", order)
    #     print("止損訂單結果：", stop_loss_order)
    #     print("止盈訂單結果：", take_profit_order)
    # print("    binance.get_trading_status()輸出結果：")

    # with open(file_path, 'r', encoding='utf-8') as file:
    #     try:
    #         data = json.load(file)
    #     except json.JSONDecodeError as e:
    #         print(f"讀取訂單記錄時出錯: {e}")
    #         data =  None
    # pprint(binance.get_open_futures_orders())
    # binance.create_stop_loss_take_profit_futures_order(            
    #         side='SELL',
    #         stop_loss_price='3130',
    #         take_profit_price='3740',
    #         quantity=0.03)
    pprint(binance.get_futures_account_balance())

