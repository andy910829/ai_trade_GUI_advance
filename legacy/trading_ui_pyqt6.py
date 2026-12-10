import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)

import sys
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                           QHBoxLayout, QLabel, QPushButton, QTextEdit, 
                           QTableWidget, QTableWidgetItem, QGroupBox,
                           QCheckBox, QScrollArea, QDialog, QLineEdit,
                           QFormLayout, QMessageBox, QRadioButton, QFrame,
                           QComboBox, QSpinBox)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QColor
import json
from datetime import datetime
from binance_api import BinanceAPI, BinanceAPIError
from prompt_v3 import Prompt
import os
from dotenv import load_dotenv
from gemini_api import AskGeminiAPI

class PromptEditDialog(QDialog):
    def __init__(self, prompt_text, parent=None):
        super().__init__(parent)
        self.setWindowTitle("編輯提示詞模板")
        self.setMinimumWidth(800)
        self.setMinimumHeight(600)
        
        layout = QVBoxLayout()
        
        # 提示詞編輯區
        self.prompt_edit = QTextEdit()
        self.prompt_edit.setPlainText(prompt_text)
        layout.addWidget(self.prompt_edit)
        
        # 按鈕區域
        button_layout = QHBoxLayout()
        save_button = QPushButton("保存")
        cancel_button = QPushButton("取消")
        
        save_button.clicked.connect(self.accept)
        cancel_button.clicked.connect(self.reject)
        
        button_layout.addWidget(save_button)
        button_layout.addWidget(cancel_button)
        layout.addLayout(button_layout)
        
        self.setLayout(layout)
    
    def get_prompt_text(self):
        return self.prompt_edit.toPlainText()

class APISettingsDialog(QDialog):
    def __init__(self, parent=None, status_callback=None):
        super().__init__(parent)
        self.status_callback = status_callback
        self.setWindowTitle("API設定")
        self.setMinimumWidth(400)
        
        layout = QVBoxLayout()
        
        # 創建表單布局
        form_layout = QFormLayout()
        
        # API Key輸入框
        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        form_layout.addRow("API Key:", self.api_key_input)
        
        # API Secret輸入框
        self.api_secret_input = QLineEdit()
        self.api_secret_input.setEchoMode(QLineEdit.EchoMode.Password)
        form_layout.addRow("API Secret:", self.api_secret_input)
        
        layout.addLayout(form_layout)
        
        # 按鈕區域
        button_layout = QHBoxLayout()
        save_button = QPushButton("保存")
        cancel_button = QPushButton("取消")
        
        save_button.clicked.connect(self.save_settings)
        cancel_button.clicked.connect(self.reject)
        
        button_layout.addWidget(save_button)
        button_layout.addWidget(cancel_button)
        layout.addLayout(button_layout)
        
        self.setLayout(layout)
        
        # 載入現有設定
        self.load_current_settings()
    
    def load_current_settings(self):
        """載入現有的API設定"""
        try:
            if os.path.exists('api_config.txt'):
                with open('api_config.txt', 'r') as f:
                    lines = f.readlines()
                    api_key_found = False
                    api_secret_found = False
                    for line in lines:
                        if line.startswith('BINANCE_API_KEY='):
                            self.api_key_input.setText(line.strip().split('=')[1])
                            api_key_found = True
                        elif line.startswith('BINANCE_API_SECRET='):
                            self.api_secret_input.setText(line.strip().split('=')[1])
                            api_secret_found = True
                    if not api_key_found or not api_secret_found:
                         if self.status_callback:
                            self.status_callback("API設定文件格式不完整", is_error=True)
            # else:
            #     if self.status_callback:
            #         self.status_callback("未找到API設定文件，請進行設定", is_warning=True)
        except Exception as e:
            # QMessageBox.warning(self, "警告", f"載入API設定時發生錯誤：{str(e)}")
            if self.status_callback:
                self.status_callback(f"載入API設定錯誤: {str(e)}", is_error=True)
    
    def save_settings(self):
        """保存API設定到api_config.txt文件"""
        api_key = self.api_key_input.text().strip()
        api_secret = self.api_secret_input.text().strip()
        
        if not api_key or not api_secret:
            QMessageBox.warning(self, "警告", "API Key和Secret不能為空！")
            return
        
        try:
            with open('api_config.txt', 'w') as f:
                f.write(f'BINANCE_API_KEY={api_key}\n')
                f.write(f'BINANCE_API_SECRET={api_secret}\n')
            
            # 設置環境變數
            os.environ['BINANCE_API_KEY'] = api_key
            os.environ['BINANCE_API_SECRET'] = api_secret
            
            # QMessageBox.information(self, "成功", "API設定已保存！")
            if self.status_callback:
                self.status_callback("API設定已成功保存！", timeout=5000)
            self.accept()
            
        except Exception as e:
            # QMessageBox.critical(self, "錯誤", f"保存設定時發生錯誤：{str(e)}")
            if self.status_callback:
                self.status_callback(f"保存API設定時發生錯誤: {str(e)}", is_error=True)

class AIModelSettingsDialog(QDialog):
    def __init__(self, gemini_api, parent=None):
        super().__init__(parent)
        self.gemini_api = gemini_api
        self.setWindowTitle("AI模型設定")
        self.setMinimumWidth(500)
        
        layout = QVBoxLayout()
        
        # 模型選擇區域
        model_group = QGroupBox("可用模型")
        model_layout = QVBoxLayout()
        
        self.model_buttons = {}
        for model_id, config in self.gemini_api.get_available_models().items():
            model_widget = QWidget()
            model_widget_layout = QHBoxLayout()
            
            # 單選按鈕
            radio = QRadioButton(config['name'])
            radio.setChecked(model_id == self.gemini_api.get_current_model())
            radio.toggled.connect(lambda checked, mid=model_id: self.on_model_selected(mid, checked))
            
            # 使用限制標籤
            limit_label = QLabel(f"限制: {config['daily_limit']}次/分鐘")
            
            model_widget_layout.addWidget(radio)
            model_widget_layout.addWidget(limit_label)
            model_widget_layout.addStretch()
            
            model_widget.setLayout(model_widget_layout)
            model_layout.addWidget(model_widget)
            self.model_buttons[model_id] = radio
        
        model_group.setLayout(model_layout)
        layout.addWidget(model_group)
        
        # 當前使用情況
        usage_group = QGroupBox("當前使用情況")
        usage_layout = QVBoxLayout()
        
        self.usage_label = QLabel()
        self.update_usage_info()
        
        usage_layout.addWidget(self.usage_label)
        usage_group.setLayout(usage_layout)
        layout.addWidget(usage_group)
        
        # 按鈕區域
        button_layout = QHBoxLayout()
        close_button = QPushButton("關閉")
        close_button.clicked.connect(self.accept)
        button_layout.addWidget(close_button)
        layout.addLayout(button_layout)
        
        self.setLayout(layout)
    
    def on_model_selected(self, model_id, checked):
        """處理模型選擇"""
        if checked:
            self.gemini_api.set_model(model_id)
            self.update_usage_info()
    
    def update_usage_info(self):
        """更新使用情況資訊"""
        usage = self.gemini_api.get_model_usage()
        reset_time = usage['reset_time'].strftime("%H:%M:%S")
        self.usage_label.setText(
            f"當前模型: {usage['name']}\n"
            f"已使用: {usage['current_requests']}/{usage['daily_limit']} 次\n"
            f"剩餘: {usage['remaining']} 次\n"
            f"下次重置時間: {reset_time}"
        )

class SymbolSettingsDialog(QDialog):
    def __init__(self, binance_api, parent=None):
        super().__init__(parent)
        self.binance_api = binance_api
        self.setWindowTitle("幣種設定")
        self.setMinimumWidth(400)
        
        layout = QVBoxLayout()
        
        # 幣種選擇區域
        symbol_group = QGroupBox("可用幣種")
        symbol_layout = QVBoxLayout()
        
        # 獲取所有可用幣種
        try:
            self.symbols = self.binance_api.get_all_symbols()
        except Exception as e:
            self.symbols = ['BTCUSDT', 'ETHUSDT', 'BNBUSDT']  # 預設幣種
            QMessageBox.warning(self, "警告", f"獲取幣種列表失敗：{str(e)}")
        
        # 創建幣種選擇列表
        self.symbol_buttons = {}
        for symbol in self.symbols:
            radio = QRadioButton(symbol)
            radio.setChecked(symbol == self.binance_api.symbol)
            radio.toggled.connect(lambda checked, sym=symbol: self.on_symbol_selected(sym, checked))
            symbol_layout.addWidget(radio)
            self.symbol_buttons[symbol] = radio
        
        symbol_group.setLayout(symbol_layout)
        layout.addWidget(symbol_group)
        
        # 按鈕區域
        button_layout = QHBoxLayout()
        close_button = QPushButton("關閉")
        close_button.clicked.connect(self.accept)
        button_layout.addWidget(close_button)
        layout.addLayout(button_layout)
        
        self.setLayout(layout)
    
    def on_symbol_selected(self, symbol, checked):
        """處理幣種選擇"""
        if checked:
            self.binance_api.set_symbol(symbol)

class TradingUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("加密貨幣自動交易系統")
        self.setGeometry(100, 100, 1200, 800)
        
        # 添加狀態列
        self.statusBar = self.statusBar()
        self.update_status("正在初始化...")
        
        # 檢查API設定
        api_setup_needed = not os.path.exists('api_config.txt')
        if api_setup_needed:
            self.update_status("警告: 請先設置API金鑰！", is_warning=True)
            # QMessageBox.warning(self, "警告", "請先設置API金鑰！")
            dialog = APISettingsDialog(self, status_callback=self.update_status)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                self.update_status("錯誤: 未設置API金鑰，程式即將退出", is_error=True)
                QMessageBox.critical(self, "錯誤", "未設置API金鑰，程式無法啟動。")
                sys.exit()
            else:
                # 重新載入環境變數確保API金鑰生效
                load_dotenv('api_config.txt', override=True)
                # 清除警告信息
                self.update_status("API設定完成", timeout=5000)
        else:
            # 如果文件存在，也載入一次
             load_dotenv('api_config.txt', override=True)
        
        # 初始化Binance API和提示詞
        try:
            self.binance = BinanceAPI(symbol='ETHUSDT')
            self.prompt = Prompt()
            self.gemini_api = AskGeminiAPI()
            self.update_status("API 初始化成功", timeout=3000)
        except BinanceAPIError as e: # 捕捉特定的API錯誤
            self.update_status(f"API初始化錯誤: {str(e)} 請檢查API設定", is_error=True)
            QMessageBox.critical(self, "API錯誤", f"初始化Binance API時發生錯誤：{str(e)}\n請檢查您的API金鑰是否正確或網路連接。")
            # 提供機會讓用戶重新設定API
            dialog = APISettingsDialog(self, status_callback=self.update_status)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                load_dotenv('api_config.txt', override=True)
                try:
                     self.binance = BinanceAPI(symbol='ETHUSDT')
                     self.prompt = Prompt()
                     self.gemini_api = AskGeminiAPI()
                     self.update_status("API 重新初始化成功", timeout=3000)
                except Exception as inner_e:
                    QMessageBox.critical(self, "錯誤", f"重新初始化API時仍然發生錯誤：{str(inner_e)}")
                    sys.exit()
            else:
                sys.exit()
        except Exception as e: # 捕捉其他可能的初始化錯誤
            self.update_status(f"初始化時發生未知錯誤: {str(e)}", is_error=True)
            QMessageBox.critical(self, "錯誤", f"初始化時發生未知錯誤：{str(e)}")
            sys.exit()
        
        # 創建主要widget和布局
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        layout = QVBoxLayout(main_widget)
        
        # 創建頂部資訊區域
        self.create_info_section(layout)
        
        # 創建K線時長選擇區域
        self.create_timeframe_section(layout)
        
        # 創建提示詞編輯區域
        self.create_prompt_section(layout)
        
        # 創建訂單資訊區域
        self.create_order_section(layout)
        
        # 創建操作按鈕區域
        self.create_control_section(layout)
        
        # 創建日誌區域
        self.create_log_section(layout)
        
        # 設置定時器更新資訊
        self.timer = QTimer()
        self.timer.timeout.connect(self.update_info)
        self.timer.start(5000)  # 每5秒更新一次
        
        # 初始化資訊
        self.update_info()
        self.update_status("系統準備就緒", timeout=5000)
    
    def create_info_section(self, layout):
        """創建頂部市場和帳戶資訊區域"""
        group_box = QGroupBox("市場與帳戶資訊")
        info_layout = QHBoxLayout()

        # 市場資訊
        market_layout = QVBoxLayout()
        self.symbol_label = QLabel("當前幣種: N/A")
        self.price_label = QLabel("價格: N/A")
        self.volume_label = QLabel("24h成交量: N/A")
        market_layout.addWidget(self.symbol_label)
        market_layout.addWidget(self.price_label)
        market_layout.addWidget(self.volume_label)
        info_layout.addLayout(market_layout)

        # 添加分隔線
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        info_layout.addWidget(separator)

        # 帳戶資訊
        account_layout = QVBoxLayout()
        self.balance_label = QLabel("帳戶餘額 (USDT): N/A")
        self.pnl_label = QLabel("總未實現盈虧: N/A")
        account_layout.addWidget(self.balance_label)
        account_layout.addWidget(self.pnl_label)
        info_layout.addLayout(account_layout)

        info_layout.addStretch() # 添加彈簧，讓資訊靠左

        group_box.setLayout(info_layout)
        layout.addWidget(group_box)

    def create_timeframe_section(self, layout):
        """創建K線時長選擇區域"""
        group_box = QGroupBox("K線時長選擇")
        layout = QHBoxLayout()
        
        # 創建K線時長選擇框
        self.timeframe_checkboxes = {}
        timeframes = ['1分鐘', '5分鐘', '15分鐘', '1小時', '4小時', '1天']
        
        for timeframe in timeframes:
            checkbox = QCheckBox(timeframe)
            checkbox.setChecked(self.prompt.selected_timeframes[timeframe])
            checkbox.stateChanged.connect(lambda state, tf=timeframe: self.on_timeframe_changed(tf, state))
            self.timeframe_checkboxes[timeframe] = checkbox
            layout.addWidget(checkbox)
        
        group_box.setLayout(layout)
        layout.addWidget(group_box)

    def create_prompt_section(self, layout):
        """創建提示詞編輯區域"""
        group_box = QGroupBox("提示詞模板")
        layout = QVBoxLayout()
        
        # 提示詞預覽
        self.prompt_preview = QTextEdit()
        self.prompt_preview.setPlainText(self.prompt.prompt_template)
        self.prompt_preview.setReadOnly(True)
        self.prompt_preview.setMaximumHeight(100)
        layout.addWidget(self.prompt_preview)
        
        # 編輯按鈕
        edit_button = QPushButton("編輯提示詞")
        edit_button.clicked.connect(self.edit_prompt)
        layout.addWidget(edit_button)
        
        group_box.setLayout(layout)
        layout.addWidget(group_box)

    def create_order_section(self, layout):
        """創建訂單/持倉資訊表格區域"""
        group_box = QGroupBox("當前持倉")
        order_layout = QVBoxLayout()
        
        self.order_table = QTableWidget()
        # 調整欄位以顯示持倉信息
        self.order_table.setColumnCount(7) 
        self.order_table.setHorizontalHeaderLabels(["交易對", "持倉數量", "開倉價格", "標記價格", "未實現盈虧", "槓桿", "持倉方向"]) 
        self.order_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers) # 禁止編輯
        self.order_table.setAlternatingRowColors(True)
        self.order_table.horizontalHeader().setStretchLastSection(True)
        
        order_layout.addWidget(self.order_table)
        group_box.setLayout(order_layout)
        layout.addWidget(group_box)
    
    def create_control_section(self, layout):
        control_group = QGroupBox("操作控制")
        control_layout = QHBoxLayout()
        
        # API設定按鈕
        api_settings_button = QPushButton("API設定")
        api_settings_button.clicked.connect(self.show_api_settings)
        control_layout.addWidget(api_settings_button)
        
        # 幣種設定按鈕
        symbol_settings_button = QPushButton("幣種設定")
        symbol_settings_button.clicked.connect(self.show_symbol_settings)
        control_layout.addWidget(symbol_settings_button)
        
        # AI模型設定按鈕
        ai_settings_button = QPushButton("AI模型設定")
        ai_settings_button.clicked.connect(self.show_ai_settings)
        control_layout.addWidget(ai_settings_button)
        
        # 手動檢查按鈕
        check_button = QPushButton("手動檢查")
        check_button.clicked.connect(self.manual_check)
        control_layout.addWidget(check_button)
        
        # 取消所有訂單按鈕
        cancel_button = QPushButton("取消所有訂單")
        cancel_button.clicked.connect(self.cancel_all_orders)
        control_layout.addWidget(cancel_button)
        
        control_group.setLayout(control_layout)
        layout.addWidget(control_group)
    
    def create_log_section(self, layout):
        log_group = QGroupBox("系統日誌")
        log_layout = QVBoxLayout()
        
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        log_layout.addWidget(self.log_text)
        
        log_group.setLayout(log_layout)
        layout.addWidget(log_group)
    
    def update_info(self):
        """定時更新市場、帳戶和持倉資訊"""
        try:
            # 更新當前幣種顯示
            self.symbol_label.setText(f"當前幣種: {self.binance.symbol}")
            
            # 更新市場資訊
            ticker = self.binance.get_ticker()
            if ticker:
                price = float(ticker.get('lastPrice', '0'))
                volume = float(ticker.get('volume', '0'))
                self.price_label.setText(f"價格: {price:.4f}") 
                self.volume_label.setText(f"24h成交量: {volume:.2f}")
            else:
                 self.price_label.setText("價格: N/A")
                 self.volume_label.setText("24h成交量: N/A")

            # 更新帳戶餘額
            balance_info = self.binance.get_account_balance()
            usdt_balance = 0.0
            if balance_info:
                for asset in balance_info:
                    if asset.get('asset') == 'USDT':
                        usdt_balance = float(asset.get('balance', 0))
                        break
            self.balance_label.setText(f"帳戶餘額 (USDT): {usdt_balance:.2f}")

            # 更新持倉資訊和計算總 PNL
            positions = self.binance.get_open_futures_orders() # 獲取持倉信息
            self.update_position_table(positions)
            
            # 計算並更新總未實現盈虧
            total_pnl = 0.0
            if positions:
                for pos in positions:
                    try:
                        if pos.get('symbol') == self.binance.symbol:
                            pnl = float(pos.get('unrealizedProfit', 0))
                            if float(pos.get('positionAmt', 0)) != 0: # 只計算有實際持倉的 PNL
                                total_pnl += pnl
                    except ValueError:
                        pass # 忽略無法轉換為浮點數的 PNL
            self.pnl_label.setText(f"總未實現盈虧 ({self.binance.symbol}): {total_pnl:.4f}")

        except BinanceAPIError as e:
            error_msg = f"更新資訊時發生API錯誤: {str(e)}"
            self.log_message(error_msg)
            self.update_status(f"更新資訊錯誤: {str(e)}", is_error=True, timeout=5000)
            # 清除可能過時的數據
            self.price_label.setText("價格: N/A")
            self.volume_label.setText("24h成交量: N/A")
            self.balance_label.setText("帳戶餘額 (USDT): N/A")
            self.pnl_label.setText("總未實現盈虧: N/A")
            self.order_table.setRowCount(0) # 清空持倉表
        except Exception as e:
            error_msg = f"更新資訊時發生未知錯誤: {str(e)}"
            self.log_message(error_msg)
            self.update_status(f"更新資訊時發生未知錯誤: {str(e)}", is_error=True, timeout=5000)
            # 清除可能過時的數據
            self.price_label.setText("價格: N/A")
            self.volume_label.setText("24h成交量: N/A")
            self.balance_label.setText("帳戶餘額 (USDT): N/A")
            self.pnl_label.setText("總未實現盈虧: N/A")
            self.order_table.setRowCount(0) # 清空持倉表
    
    def update_position_table(self, positions):
        """更新持倉資訊表格"""
        self.order_table.setRowCount(0) # 清空表格
        if not positions:
            return

        # 過濾掉沒有實際持倉的數據 (positionAmt 為 0)
        active_positions = [pos for pos in positions if float(pos.get('positionAmt', 0)) != 0]
        self.order_table.setRowCount(len(active_positions))

        for row, position in enumerate(active_positions):
            symbol = position.get('symbol', 'N/A')
            amount = float(position.get('positionAmt', '0'))
            entry_price = float(position.get('entryPrice', '0'))
            mark_price = float(position.get('markPrice', '0'))
            pnl = float(position.get('unrealizedProfit', '0'))
            leverage = position.get('leverage', 'N/A')
            position_side = "多頭" if amount > 0 else "空頭" if amount < 0 else "-" # 判斷持倉方向
            amount_str = f"{amount:.8f}" # 格式化數量
            entry_price_str = f"{entry_price:.4f}"
            mark_price_str = f"{mark_price:.4f}"
            pnl_str = f"{pnl:.4f}"

            self.order_table.setItem(row, 0, QTableWidgetItem(symbol))
            self.order_table.setItem(row, 1, QTableWidgetItem(amount_str))
            self.order_table.setItem(row, 2, QTableWidgetItem(entry_price_str))
            self.order_table.setItem(row, 3, QTableWidgetItem(mark_price_str))
            self.order_table.setItem(row, 4, QTableWidgetItem(pnl_str))
            self.order_table.setItem(row, 5, QTableWidgetItem(str(leverage)))
            self.order_table.setItem(row, 6, QTableWidgetItem(position_side))
            
             # 根據 PNL 設置顏色
            pnl_item = self.order_table.item(row, 4)
            if pnl > 0:
                pnl_item.setForeground(QColor('green'))
            elif pnl < 0:
                pnl_item.setForeground(QColor('red'))
                
        self.order_table.resizeColumnsToContents()
    
    def manual_check(self):
        """手動檢查交易機會"""
        try:
            # 獲取當前市場資訊
            ticker = self.binance.get_ticker()
            price = float(ticker['price'])
            
            # 獲取K線數據
            klines = {}
            for timeframe in self.prompt.selected_timeframes:
                if timeframe == '1分鐘':
                    klines['1m'] = self.binance.get_kline_1m()
                elif timeframe == '5分鐘':
                    klines['5m'] = self.binance.get_kline_5m()
                elif timeframe == '15分鐘':
                    klines['15m'] = self.binance.get_kline_15m()
                elif timeframe == '1小時':
                    klines['1h'] = self.binance.get_kline_1h()
                elif timeframe == '4小時':
                    klines['4h'] = self.binance.get_kline_4h()
                elif timeframe == '1天':
                    klines['1d'] = self.binance.get_kline_1d()
            
            # 生成提示詞
            prompt_text = self.prompt.get_prompt_for_new_order(klines)
            
            # 發送到AI模型
            response = self.gemini_api.ask(prompt_text)
            
            # 處理回應
            if response and '交易機會' in response and response['交易機會'] == '是':
                self.log_message(f"發現交易機會！建議價格：{response['建議價格']}，建議數量：{response['建議交易量']}")
                # 這裡可以添加自動下單邏輯
            else:
                self.log_message("當前沒有合適的交易機會")
            
        except Exception as e:
            self.log_message(f"檢查交易機會時發生錯誤: {str(e)}")
    
    def cancel_all_orders(self):
        try:
            orders = self.binance.get_open_futures_orders()
            for order in orders:
                self.binance.cancel_order(order['orderId'])
            self.log_message("已取消所有訂單")
            self.update_position_table(orders)
        except Exception as e:
            self.log_message(f"取消訂單時發生錯誤: {str(e)}")
    
    def on_timeframe_changed(self, timeframe, state):
        """處理K線時長選擇變更"""
        self.prompt.set_timeframe_selection(timeframe, state == Qt.CheckState.Checked.value)
        self.log_message(f"已{'啟用' if state == Qt.CheckState.Checked.value else '禁用'} {timeframe} K線")

    def edit_prompt(self):
        """編輯提示詞模板"""
        dialog = PromptEditDialog(self.prompt.prompt_template, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_prompt = dialog.get_prompt_text()
            self.prompt.update_prompt_template(new_prompt)
            self.prompt_preview.setPlainText(new_prompt)
            self.log_message("已更新提示詞模板")
    
    def show_api_settings(self):
        """顯示API設定對話框"""
        dialog = APISettingsDialog(self, status_callback=self.update_status)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                # 重新初始化Binance API 以應用新的設定
                load_dotenv('api_config.txt', override=True)
                self.binance = BinanceAPI(symbol=self.binance.symbol) # 使用當前幣種重新初始化
                self.log_message("API設定已更新並重新加載")
                self.update_status("API設定已更新", timeout=5000)
                self.update_info()  # 立即更新資訊以確認連接
            except BinanceAPIError as e:
                self.update_status(f"更新API設定後初始化錯誤: {str(e)} 請重新設定", is_error=True)
                QMessageBox.critical(self, "API錯誤", f"應用新的API設定時發生錯誤：{str(e)}")
            except Exception as e:
                 self.update_status(f"更新API設定時發生未知錯誤: {str(e)}", is_error=True)
                 QMessageBox.critical(self, "錯誤", f"應用新的API設定時發生未知錯誤：{str(e)}")
        else:
             self.update_status("API設定未更改", timeout=3000)
    
    def show_ai_settings(self):
        """顯示AI模型設定對話框"""
        dialog = AIModelSettingsDialog(self.gemini_api, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.log_message("AI模型設定已更新")
            self.update_info()  # 立即更新資訊
    
    def show_symbol_settings(self):
        """顯示幣種設定對話框"""
        dialog = SymbolSettingsDialog(self.binance, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            new_symbol = self.binance.symbol
            self.log_message(f"已切換至 {new_symbol} 交易對")
            self.update_status(f"已切換至 {new_symbol}", timeout=3000)
            self.update_info()  # 立即更新資訊以反映新幣種
        else:
             self.update_status("幣種未更改", timeout=3000)
    
    def log_message(self, message):
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.log_text.append(f"[{current_time}] {message}")

    def update_status(self, message, timeout=0, is_error=False, is_warning=False):
        """更新狀態列信息"""
        if is_error:
            self.statusBar.setStyleSheet("color: red")
        elif is_warning:
            self.statusBar.setStyleSheet("color: orange")
        else:
            self.statusBar.setStyleSheet("") # 恢復預設顏色
        self.statusBar.showMessage(message, timeout)

    def create_symbol_section(self):
        """創建幣種設定區域"""
        symbol_group = QGroupBox("幣種設定")
        symbol_layout = QVBoxLayout()
        
        # 幣種選擇區域
        symbol_select_layout = QHBoxLayout()
        self.symbol_combo = QComboBox()
        self.symbol_combo.addItems(self.binance.get_all_symbols())
        self.symbol_combo.setCurrentText(self.binance.symbol)
        self.symbol_combo.currentTextChanged.connect(self.change_symbol)
        symbol_select_layout.addWidget(QLabel("選擇幣種:"))
        symbol_select_layout.addWidget(self.symbol_combo)
        symbol_select_layout.addStretch()
        
        # 槓桿設定區域
        leverage_layout = QHBoxLayout()
        self.leverage_spin = QSpinBox()
        self.leverage_spin.setRange(1, 125)
        self.leverage_spin.setValue(20)
        self.leverage_spin.valueChanged.connect(self.change_leverage)
        leverage_layout.addWidget(QLabel("槓桿倍數:"))
        leverage_layout.addWidget(self.leverage_spin)
        leverage_layout.addStretch()
        
        # 添加到主佈局
        symbol_layout.addLayout(symbol_select_layout)
        symbol_layout.addLayout(leverage_layout)
        symbol_group.setLayout(symbol_layout)
        
        return symbol_group

    def change_symbol(self, symbol):
        """切換交易幣種"""
        try:
            self.binance.set_symbol(symbol)
            self.update_info()  # 更新資訊顯示
            self.update_status(f"已切換至 {symbol}", "normal")
        except Exception as e:
            self.update_status(f"切換幣種失敗: {str(e)}", "error")
            print(f"切換幣種時發生錯誤: {e}")

    def change_leverage(self, leverage):
        """修改槓桿倍數"""
        try:
            self.binance.change_futures_leverage(leverage)
            self.update_status(f"槓桿已修改為 {leverage}x", "normal")
        except Exception as e:
            self.update_status(f"修改槓桿失敗: {str(e)}", "error")
            print(f"修改槓桿時發生錯誤: {e}")

    def create_central_widget(self):
        """創建中央部件"""
        central_widget = QWidget()
        main_layout = QVBoxLayout()
        
        # 添加幣種設定區域
        symbol_section = self.create_symbol_section()
        main_layout.addWidget(symbol_section)
        
        # 添加市場和帳戶資訊區域
        info_section = self.create_info_section()
        main_layout.addWidget(info_section)
        
        # 添加交易區域
        trading_section = self.create_trading_section()
        main_layout.addWidget(trading_section)
        
        # 添加訂單歷史區域
        history_section = self.create_history_section()
        main_layout.addWidget(history_section)
        
        central_widget.setLayout(main_layout)
        return central_widget

if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = TradingUI()
    window.show()
    
    # 在應用程式退出前關閉 Binance 客戶端連接
    app.aboutToQuit.connect(lambda: window.binance.close() if hasattr(window, 'binance') else None)
    
    sys.exit(app.exec()) 