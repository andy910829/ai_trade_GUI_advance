import json
from typing import Dict, Optional
from binance_api import BinanceAPI, BinanceAPIError
from loguru import logger
import re
from binance.enums import SIDE_BUY, SIDE_SELL
from binance.helpers import round_step_size

class AIResponseHandler:
    def __init__(self, binance_api: BinanceAPI):
        self.binance = binance_api
        
    def parse_response(self, response_text: Optional[str]) -> Optional[Dict]:
        """解析 AI 回覆 (通常是 JSON 格式)"""
        if not response_text:
            logger.error("收到的 AI 回應為空")
            return None
            
        try:
            # 嘗試從 ```json ... ``` 中提取 JSON
            json_match = re.search(r"```json\n(.*?)\n```", response_text, re.DOTALL)
            if json_match:
                json_str = json_match.group(1).strip()
                logger.debug(f"從 Markdown 區塊中提取到的 JSON 字符串: {json_str}")
            else:
                # 如果沒有找到 Markdown 區塊，假設整個回應就是 JSON
                json_str = response_text.strip()
                logger.debug("未找到 Markdown JSON 區塊，嘗試直接解析整個回應")
                
            # 移除可能存在的 UTF-8 BOM (Byte Order Mark)
            if json_str.startswith('\ufeff'):
                json_str = json_str.lstrip('\ufeff')
                logger.debug("移除了 JSON 字符串開頭的 BOM")
                
            parsed_data = json.loads(json_str)
            
            # 驗證基本結構
            if not isinstance(parsed_data, dict):
                 logger.error(f"解析後的數據不是有效的字典格式: {parsed_data}")
                 return None
                 
            # 在舊的 _process_ai_response 中，action 的鍵名似乎是 'action'
            # 但在 _build_new_order_prompt 的範例中是 'action'
            # 這裡統一檢查 'action' 是否存在
            if 'action' not in parsed_data:
                logger.warning(f"解析到的 JSON 中缺少必要的 'action' 鍵: {parsed_data}")
                # 即使缺少 action，也可能包含 reason，先返回，由 execute_action 處理
                # return None 
                
            logger.info(f"成功解析 AI 回應: {parsed_data}")
            return parsed_data
            
        except json.JSONDecodeError as e:
            logger.error(f"解析 AI 回應 JSON 時失敗: {e}")
            logger.error(f"解析失敗的原始字符串 (提取後): '{json_str}'")
            # 可以選擇記錄原始 response_text
            # logger.error(f"完整的原始回應: '{response_text}'")
            return None
        except Exception as e:
            logger.error(f"解析 AI 回應時發生未知錯誤: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return None
            
    def execute_action(self, action_data: Dict, symbol: Optional[str] = None) -> bool:
        """根據解析後的 action_data 執行相應操作，針對指定的 symbol。"""
        action = action_data.get('action', 'UNKNOWN').upper()
        reason = action_data.get('reason', '(無理由)')
        
        # 檢查 symbol 是否提供 (對於需要交易對的操作)
        if action in ["OPEN_POSITION", "MODIFY_SL_TP", "CLOSE_POSITION"] and not symbol:
             logger.error(f"執行操作 '{action}' 時缺少必要的 symbol 參數。")
             return False

        logger.info(f"準備執行 AI 建議的操作: {action} (符號: {symbol or 'N/A'}), 原因: {reason}")
        
        try:
            if action == "OPEN_POSITION":
                # 將 symbol 傳遞給處理函數
                return self._handle_open_position(action_data, symbol) 
            elif action == "MODIFY_SL_TP":
                # 將 symbol 傳遞給處理函數
                return self._handle_modify_sl_tp(action_data, symbol)
            elif action == "CLOSE_POSITION":
                # 將 symbol 傳遞給處理函數
                return self._handle_close_position(action_data, symbol)
            elif action == "WAIT":
                logger.info("AI 建議等待，不執行任何操作。")
                return True # 等待操作本身是成功的
            else:
                logger.warning(f"收到未知的操作指令: {action}")
                return False
        except BinanceAPIError as e:
             logger.error(f"執行操作 {action} 時幣安 API 出錯 ({symbol}): {e}")
             return False
        except Exception as e:
            logger.error(f"執行操作 {action} 時發生未知錯誤 ({symbol}): {e}")
            import traceback
            logger.error(traceback.format_exc())
            return False

    def _handle_open_position(self, data: Dict, symbol: str) -> bool:
        """處理開倉操作，包含數量計算和止損止盈。"""
        required_fields = ['side', 'quantity_percent']
        if not all(field in data for field in required_fields):
            logger.error(f"開倉操作 ({symbol}) 缺少必要字段: {required_fields}")
            return False
            
        side = data['side'].upper()
        # quantity_percent 應為 0 到 1 之間的小數
        try:
             quantity_percent = float(data['quantity_percent'])
             if not (0 < quantity_percent <= 1):
                  raise ValueError("百分比必須在 0 和 1 之間 (不包含 0)")
        except (ValueError, TypeError) as e:
             logger.error(f"無效的開倉百分比: {data.get('quantity_percent')} ({symbol}) - {e}")
             return False
             
        stop_loss_price = data.get('stop_loss')
        take_profit_price = data.get('take_profit')
        
        if side not in [SIDE_BUY, SIDE_SELL]:
             logger.error(f"無效的開倉方向: {side} ({symbol})" )
             return False

        logger.info(f"準備開倉 {symbol}: 方向={side}, 比例={quantity_percent*100:.2f}%, SL={stop_loss_price or '無'}, TP={take_profit_price or '無'}")

        try:
            # --- 1. 獲取計算數量所需的數據 --- 
            # 獲取可用餘額 (USDT)
            balance_info = self.binance.get_futures_account_balance(asset='USDT')
            if not balance_info or not isinstance(balance_info, list) or len(balance_info) == 0:
                 logger.error(f"無法獲取 USDT 帳戶餘額 ({symbol})。")
                 return False
            available_balance = float(balance_info[0].get('availableBalance', 0))
            if available_balance <= 0:
                 logger.error(f"帳戶可用 USDT 餘額不足 ({available_balance}) ({symbol})。")
                 return False
            logger.debug(f"可用餘額 (USDT): {available_balance}")
            
            # 獲取當前價格
            current_price = self.binance.get_price(symbol=symbol)
            if not current_price or current_price <= 0:
                 logger.error(f"無法獲取有效的當前價格 ({current_price}) ({symbol})。")
                 return False
            logger.debug(f"當前價格: {current_price}")

            # 獲取槓桿 (從持倉信息中讀取)
            position_info_list = self.binance.get_position_info(symbol=symbol)
            if position_info_list is None: # API 出錯
                 logger.error(f"無法獲取持倉信息 (用於讀取槓桿) ({symbol})。")
                 return False
            leverage = 20 # 預設槓桿
            if isinstance(position_info_list, list) and len(position_info_list) > 0:
                 # 即使 positionAmt 為 0，也應該有槓桿信息
                 leverage = int(position_info_list[0].get('leverage', leverage))
            logger.debug(f"當前槓桿: {leverage}")

            # 獲取數量精度
            quantity_precision = self.binance.get_quantity_precision(symbol=symbol)
            step_size = 1 / (10 ** quantity_precision)
            logger.debug(f"數量精度: {quantity_precision}, 步長: {step_size}")

            # --- 2. 計算實際下單數量 --- 
            position_value_usdt = available_balance * leverage * quantity_percent
            quantity_raw = position_value_usdt / current_price
            calculated_quantity = round_step_size(quantity_raw, step_size)
            
            logger.info(f"計算出的下單數量 ({symbol}): 原始={quantity_raw:.8f}, 格式化後={calculated_quantity}")
            
            # 檢查計算出的數量是否有效
            # 需要加入最小下單量檢查 (從 get_symbol_info 獲取 filters -> LOT_SIZE -> minQty)
            # 暫時先檢查是否大於 0
            if calculated_quantity <= 0:
                 logger.error(f"計算出的下單數量 ({calculated_quantity}) 無效，可能由於餘額、槓桿或百分比設置 ({symbol})。")
                 return False
                 
            # --- 3. 執行市價開倉訂單 --- 
            logger.info(f"執行市價開倉 ({symbol}): Side={side}, Quantity={calculated_quantity}")
            market_order_result = self.binance.create_market_order(
                symbol=symbol,
                side=side,
                quantity=calculated_quantity
            )
            
            if not market_order_result or market_order_result.get('status') != 'FILLED': # 假設市價單會立即成交
                logger.error(f"市價開倉訂單失敗或未完全成交 ({symbol})。 結果: {market_order_result}")
                # 是否需要嘗試取消？市價單通常無法取消
                return False
            logger.info(f"市價開倉訂單成功 ({symbol})。 ID: {market_order_result.get('orderId')}")
            
            # --- 4. 執行止損/止盈訂單 (如果需要) --- 
            close_side = SIDE_SELL if side == SIDE_BUY else SIDE_BUY # 平倉方向
            sl_tp_success = True # 追蹤止損止盈訂單的成功狀態
            
            # 創建止損訂單
            if stop_loss_price is not None:
                try:
                    stop_loss_price_float = float(stop_loss_price)
                    logger.info(f"創建止損訂單 ({symbol}): Side={close_side}, Quantity={calculated_quantity}, StopPrice={stop_loss_price_float}")
                    sl_order = self.binance.create_stop_loss_order(
                        symbol=symbol,
                        side=close_side,
                        quantity=calculated_quantity, 
                        stop_price=stop_loss_price_float,
                        reduce_only=True
                    )
                    if not sl_order:
                        logger.error(f"創建止損訂單失敗 ({symbol})。")
                        sl_tp_success = False
                    else:
                        logger.info(f"成功創建止損訂單 ({symbol})。 ID: {sl_order.get('orderId')}")
                except ValueError:
                     logger.error(f"無效的止損價格: {stop_loss_price} ({symbol})" )
                     sl_tp_success = False
                except BinanceAPIError as sl_err:
                     logger.error(f"創建止損訂單時 API 出錯 ({symbol}): {sl_err}")
                     sl_tp_success = False
                except Exception as sl_generic_err:
                     logger.error(f"創建止損訂單時未知錯誤 ({symbol}): {sl_generic_err}")
                     sl_tp_success = False
                     
            # 創建止盈訂單
            if take_profit_price is not None and sl_tp_success: # 如果止損失敗，可能也不想下止盈了？(或者分開處理成功狀態)
                try:
                    take_profit_price_float = float(take_profit_price)
                    logger.info(f"創建止盈訂單 ({symbol}): Side={close_side}, Quantity={calculated_quantity}, StopPrice={take_profit_price_float}")
                    tp_order = self.binance.create_take_profit_order(
                        symbol=symbol,
                        side=close_side,
                        quantity=calculated_quantity,
                        stop_price=take_profit_price_float,
                        reduce_only=True
                    )
                    if not tp_order:
                        logger.error(f"創建止盈訂單失敗 ({symbol})。")
                        sl_tp_success = False
                    else:
                        logger.info(f"成功創建止盈訂單 ({symbol})。 ID: {tp_order.get('orderId')}")
                except ValueError:
                     logger.error(f"無效的止盈價格: {take_profit_price} ({symbol})" )
                     sl_tp_success = False
                except BinanceAPIError as tp_err:
                     logger.error(f"創建止盈訂單時 API 出錯 ({symbol}): {tp_err}")
                     sl_tp_success = False
                except Exception as tp_generic_err:
                     logger.error(f"創建止盈訂單時未知錯誤 ({symbol}): {tp_generic_err}")
                     sl_tp_success = False
                     
            # 返回最終結果 (市價單成功 + 止損止盈單成功)
            return sl_tp_success
            
        except BinanceAPIError as api_e:
             logger.error(f"處理開倉操作時幣安 API 出錯 ({symbol}): {api_e}")
             return False
        except ValueError as val_e:
             logger.error(f"處理開倉操作時數值錯誤 ({symbol}): {val_e}")
             return False
        except Exception as e:
            logger.error(f"處理開倉操作時發生未知錯誤 ({symbol}): {e}")
            import traceback
            logger.error(traceback.format_exc())
            return False

    def _handle_modify_sl_tp(self, data: Dict, symbol: str) -> bool:
        """處理修改止損止盈操作"""
        stop_loss = data.get('stop_loss')
        take_profit = data.get('take_profit')

        if stop_loss is None and take_profit is None:
            logger.warning("修改止損止盈操作未提供任何價格，操作取消。")
            return False # 或者 True，取決於是否認為這是成功

        logger.info(f"嘗試修改 {symbol} 的止損/止盈: SL={stop_loss or '無'}, TP={take_profit or '無'}")

        # 1. 獲取當前該 symbol 的持倉信息 (需要 positionAmt 和 side)
        position_info = None
        try:
             if hasattr(self.binance, 'get_position_info'):
                  positions = self.binance.get_position_info(symbol=symbol)
                  if isinstance(positions, list):
                       for pos in positions:
                            if float(pos.get('positionAmt', 0)) != 0:
                                 position_info = pos
                                 break
                  elif isinstance(positions, dict) and float(positions.get('positionAmt', 0)) != 0:
                       position_info = positions
             if not position_info:
                  logger.warning(f"嘗試修改止損止盈時未找到 {symbol} 的有效持倉。")
                  return False # 沒有持倉，無法修改
        except Exception as e:
             logger.error(f"修改止損止盈時獲取持倉信息失敗: {e}")
             return False
             
        position_amt_str = position_info.get('positionAmt')
        position_amt = float(position_amt_str) if position_amt_str else 0.0
        side = 'BUY' if position_amt > 0 else 'SELL'
        close_side = 'SELL' if side == 'BUY' else 'BUY' # 平倉方向
        abs_quantity = abs(position_amt)

        # 2. 取消該 symbol 當前所有未成交的止損和止盈訂單
        try:
            logger.debug(f"正在取消 {symbol} 的現有止損/止盈訂單...")
            success = self.binance.cancel_all_open_orders_by_type(symbol=symbol, order_types=['STOP_MARKET', 'TAKE_PROFIT_MARKET'])
            if success:
                 logger.debug(f"成功取消 {symbol} 的現有止損/止盈訂單。")
            else:
                 logger.warning(f"取消 {symbol} 的現有止損/止盈訂單可能未完全成功 (或無訂單可取消)。")
                 # 即使取消失敗，也嘗試創建新的
        except Exception as e:
            logger.error(f"取消 {symbol} 舊止損止盈訂單時出錯: {e}")
            # 繼續嘗試創建新的

        # 3. 創建新的止損和/或止盈訂單
        sl_success = True
        tp_success = True

        if stop_loss is not None:
            logger.info(f"正在為 {symbol} 創建新的止損單: {stop_loss}")
            sl_order = self.binance.create_stop_loss_order(
                symbol=symbol,
                side=close_side,
                quantity=abs_quantity,
                stop_price=float(stop_loss)
            )
            if not sl_order:
                 logger.error(f"創建 {symbol} 的止損單失敗。")
                 sl_success = False
            else:
                 logger.info(f"成功創建止損單: {sl_order}")

        if take_profit is not None:
            logger.info(f"正在為 {symbol} 創建新的止盈單: {take_profit}")
            tp_order = self.binance.create_take_profit_order(
                symbol=symbol,
                side=close_side,
                quantity=abs_quantity,
                stop_price=float(take_profit)
            )
            if not tp_order:
                 logger.error(f"創建 {symbol} 的止盈單失敗。")
                 tp_success = False
            else:
                 logger.info(f"成功創建止盈單: {tp_order}")

        return sl_success and tp_success # 只有全部成功才算成功

    def _handle_close_position(self, data: Dict, symbol: str) -> bool:
        """處理平倉操作"""
        try:
             # AI 回應中的 'close_percent' 預期是 0 到 1 的小數
             # close_position_market 方法預期是 0 到 100 的百分比
             close_percent_decimal = float(data.get('close_percent', 1.0)) # 預設平掉 100%
             if not (0 < close_percent_decimal <= 1):
                 # raise ValueError(f"無效的平倉百分比小數: {close_percent_decimal}")
                 logger.error(f"AI回應中提供的平倉百分比無效: {close_percent_decimal} (應介於 0 和 1 之間) ({symbol})。")
                 return False
             # 轉換為 0 到 100 的值傳遞給 API 方法
             close_percent_api = close_percent_decimal * 100.0 
             
        except (ValueError, TypeError) as e:
             logger.error(f"無效的平倉百分比值: {data.get('close_percent')} ({symbol}) - {e}")
             return False
             
        # --- 實際調用 Binance API --- 
        logger.info(f"嘗試市價平倉 {symbol}: 比例={close_percent_api:.2f}% (來自AI的小數: {close_percent_decimal})" )
        
        try:
             # 調用我們在 binance_api.py 中實現的方法，它接受 0-100 的百分比
             close_result = self.binance.close_position_market(
                 symbol=symbol,
                 close_percent=close_percent_api 
             )
             
             if close_result:
                 # close_position_market 成功時返回訂單字典，失敗時返回 None
                 logger.info(f"市價平倉請求已提交成功 ({symbol})。 結果: {close_result}")
                 return True
             else:
                 # close_position_market 內部應已記錄錯誤
                 logger.error(f"市價平倉請求失敗 ({symbol})。 (由 binance_api.close_position_market 返回 None)")
                 return False
                 
        except BinanceAPIError as api_e:
             logger.error(f"處理平倉操作時幣安 API 出錯 ({symbol}): {api_e}")
             return False
        except Exception as e:
            logger.error(f"處理平倉操作時發生未知錯誤 ({symbol}): {e}")
            import traceback
            logger.error(traceback.format_exc())
            return False 