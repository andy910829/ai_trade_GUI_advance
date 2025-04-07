import tkinter as tk
from tkinter import ttk, scrolledtext, simpledialog, messagebox, font
import threading
import time
import json
import os
import re
import logging
import sys # 導入 sys 模組
from datetime import datetime, timedelta
import warnings
from typing import Optional
import pandas as pd # 導入 pandas

warnings.filterwarnings("ignore", category=DeprecationWarning)

# Dynamically import API and Indicator classes
try:
    from binance_api import BinanceAPI, BinanceAPIError
except ImportError as e:
    messagebox.showerror("Import Error", f"Failed to import BinanceAPI: {e}\nPlease ensure binance_api.py is in the correct path.")
    exit()

try:
    from calculate_indicators import TechnicalIndicators
except ImportError as e:
    messagebox.showerror("Import Error", f"Failed to import TechnicalIndicators: {e}\nPlease ensure calculate_indicators.py is in the correct path.")
    exit()

try:
    import google.generativeai as genai
    from google.api_core.exceptions import GoogleAPICallError, RetryError
except ImportError:
    messagebox.showerror("Import Error", "Failed to import Google Generative AI library. \nPlease install it using: pip install google-generativeai")
    exit()
    
try:
    from dotenv import load_dotenv
except ImportError:
     messagebox.showerror("Import Error", "Failed to import python-dotenv. \nPlease install it using: pip install python-dotenv")
     exit()

try:
    # 改回絕對導入
    from prompt_template import PromptTemplate
    from ai_response_handler import AIResponseHandler
except ImportError as e:
    # 更新錯誤訊息，提示檢查路徑或運行目錄
    messagebox.showerror("Import Error", f"無法導入 prompt_template 或 ai_response_handler 模組: {e}\\n請確認 prompt_template.py 和 ai_response_handler.py 檔案位於 ai_trading 目錄下，並且您是從項目的根目錄 (ai_trading 的上一層目錄) 運行此腳本，或者檢查您的 Python 路徑設定。")
    exit()

# Basic logging setup (before UI)
LOG_FORMAT = '[%(asctime)s] [%(levelname)s] %(message)s'
date_fmt = '%Y-%m-%d %H:%M:%S'
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt=date_fmt)

# 目錄常量
PROMPT_LOG_DIR = 'prompts'

class TradingUI:
    def __init__(self, root):
        self.root = root
        self.root.title("AI Trading Assistant")
        self.root.geometry("1000x700")
        
        # 狀態變數
        self.strategy_running = False
        self.strategy_thread = None
        self.strategy_interval_var = tk.IntVar(value=60) # 預設 60 秒
        self.strategy_interval_seconds = self.strategy_interval_var.get()
        self.log_messages = []
        self.ai_settings = {} # 存儲 AI 設定 (週期、指標、數量)
        self.gemini_configured = False # 添加標記
        self.gemini_initialized = False # 添加標記
        self.ai_model = None # 確保 ai_model 初始化為 None
        self.all_symbols = [] # 新增：初始化 all_symbols 屬性

        # 載入通用設定 (包括執行間隔)
        self._load_general_settings()

        # --- 步驟 1: 檢查/加載 API 設定到環境變數 --- 
        self.check_api_settings() 
        
        # --- 步驟 2: 嘗試初始化 Binance API --- 
        try:
            self.binance = BinanceAPI()
            self.log_message("Binance API 初始化成功。", level='info')
        except BinanceAPIError as api_err:
            self.binance = None
            self.log_message(f"Binance API 初始化失敗: {api_err}", level='error')
            messagebox.showerror("API 錯誤", f"Binance API 初始化失敗: {api_err}\n請檢查 api_config.txt")
        except Exception as init_err:
            self.binance = None
            self.log_message(f"Binance API 初始化時發生未知錯誤: {init_err}", level='error')
            messagebox.showerror("初始化錯誤", f"Binance API 初始化時發生未知錯誤: {init_err}")

        # --- 步驟 3: 嘗試初始化 Gemini AI (現在環境變數應該已從文件加載) --- 
        try:
            # 再次檢查環境變數 (可能由 check_api_settings 加載)
            api_key = os.environ.get('GOOGLE_API_KEY') 
            if not api_key:
                 self.log_message("環境變數 GOOGLE_API_KEY 未設定 (即使在檢查設定後)。", level='warning')
                 raise ValueError("環境變數 GOOGLE_API_KEY 未設定。")
                 
            # 使用 _configure_gemini 和 _initialize_ai_model 方法
            # 這兩個方法內部會檢查 os.getenv('GOOGLE_API_KEY')
            self._configure_gemini()
            self._initialize_ai_model()
            
            if not self.ai_model: # 如果初始化仍然失敗
                 raise Exception("AI 模型實例未能創建。")
                 
        except ValueError as ve: 
             self.log_message(f"Gemini AI 配置失敗: {ve}", level='error')
             # 不再在此處彈窗，因為 check_api_settings 可能已經彈過
             # messagebox.showwarning("AI 警告", f"Gemini AI 配置失敗: {ve}\n請設定 GOOGLE_API_KEY 環境變數。")
        except Exception as gemini_err:
            # 記錄實際錯誤以便調試
            self.log_message(f"Gemini AI 模型初始化失敗: {gemini_err}", level='error') 
            import traceback
            self.log_message(traceback.format_exc(), level='error') 
            # 不再在此處彈窗
            # messagebox.showwarning("AI 警告", f"Gemini AI 初始化失敗: {gemini_err}\n請檢查 GOOGLE_API_KEY 環境變數或網路連線。")
            
        # --- 步驟 4: 初始化其他組件 --- 
        self.prompt_template = PromptTemplate()
        self.ai_handler = AIResponseHandler(self.binance) if self.binance else None
        self.technical_indicators = TechnicalIndicators(self.binance) if self.binance else None
        if not self.technical_indicators:
             self.log_message("TechnicalIndicators 初始化失敗 (Binance API 未就緒)", level='warning')

        # 加載 AI 提示詞相關設定 (數據選項)
        self._load_ai_prompt_settings() 
        
        # --- 步驟 5: UI 設置 --- 
        try:
            self.configure_styles()
            self.setup_ui()
            self.root.protocol("WM_DELETE_WINDOW", self.on_closing) # 綁定關閉事件
        except Exception as ui_e:
            self.log_message(f"UI 初始化失敗: {ui_e}", level='critical')
            messagebox.showerror("嚴重錯誤", f"UI 初始化失敗: {ui_e}")
            if self.root:
                 self.root.destroy()
            sys.exit(1)
            
        # --- 步驟 6: 初始信息更新 (如果 Binance 成功) --- 
        if self.binance:
            self.update_info()
            self.start_update_timer() # 只有 Binance 成功才啟動定時更新

    def configure_styles(self):
        """設定 ttk 元件的樣式"""
        style = ttk.Style()
        
        # 設定預設主題 (可以根據需要更改, e.g., 'clam', 'alt', 'default', 'classic')
        try:
            # 嘗試使用 'clam' 或其他現代主題
            style.theme_use('clam') 
        except tk.TclError:
            # 如果主題不存在，則使用預設主題
            print("警告: 'clam' 主題不可用，使用預設主題。")
            style.theme_use('default')

        # 設定視窗背景色
        self.root.configure(bg='#f0f0f0')

        # 自訂按鈕樣式
        style.configure('TButton', padding=6, relief="flat",
                        background="#cccccc", foreground="black")
        style.map('TButton',
                  foreground=[('pressed', 'black'), ('active', 'blue')],
                  background=[('pressed', '!disabled', '#aaaaaa'), ('active', '#e0e0e0')])

        # 自訂標籤樣式
        style.configure('TLabel', background='#f0f0f0', foreground='black', font=('Helvetica', 10))
        style.configure('Header.TLabel', font=('Helvetica', 12, 'bold'))

        # 自訂 Treeview 樣式
        style.configure("Treeview", 
                        background="#ffffff",
                        foreground="black",
                        rowheight=25,
                        fieldbackground="#ffffff")
        style.map('Treeview', background=[('selected', '#347083')])
        style.configure("Treeview.Heading",
                        background="#d9d9d9",
                        foreground="black",
                        relief="flat",
                        font=('Helvetica', 10, 'bold'))
        style.map("Treeview.Heading",
                  background=[('active', '#c0c0c0')])

        # 自訂 Combobox 樣式
        style.configure('TCombobox', padding=5)
        style.map('TCombobox', fieldbackground=[('readonly', '#ffffff')])

        # 自訂框架樣式
        style.configure('TFrame', background='#f0f0f0')
        style.configure('Info.TFrame', background='#e0e0e0', borderwidth=1, relief='solid')

        # 自訂文字區域樣式 (雖然 Text 不是 ttk 元件，但可以設定其背景)
        # 對於 tk.Text, 通常直接設定其選項

    def create_widgets(self):
        # ... (創建元件的代碼)
        pass

    def _configure_gemini(self):
        """在獲取配置後配置 Gemini API"""
        if self.gemini_configured: # 如果已配置，不再重複
             return
             
        GOOGLE_API_KEY = os.getenv('GOOGLE_API_KEY')
        if GOOGLE_API_KEY:
            try:
                genai.configure(api_key=GOOGLE_API_KEY)
                self.log_message("Gemini API 已成功配置。", level='debug') # 改為 debug 級別
                self.gemini_configured = True
            except Exception as e:
                self.log_message(f"配置 Gemini API 時出錯: {e}", level='error')
                self.gemini_configured = False
        else:
             self.log_message("未在配置或環境變數中找到 GOOGLE_API_KEY。AI 功能將無法使用。", level='warning')
             self.gemini_configured = False

    def _initialize_ai_model(self):
        """初始化 Gemini AI 模型"""
        if self.gemini_initialized: # 如果已初始化，不再重複
             return
             
        if self.gemini_configured: # 只有成功配置後才初始化
            try:
                self.ai_model = genai.GenerativeModel(
                    'gemini-1.5-flash',
                    safety_settings={
                         'HATE': 'BLOCK_NONE',
                         'HARASSMENT': 'BLOCK_NONE',
                         'SEXUAL' : 'BLOCK_NONE',
                         'DANGEROUS' : 'BLOCK_NONE'
                    }
                )
                self.log_message("Gemini AI 模型已初始化。", level='debug') # 改為 debug 級別
                self.gemini_initialized = True
            except Exception as e:
                self.log_message(f"初始化 Gemini AI 模型失敗: {e}", level='error')
                self.ai_model = None
                self.gemini_initialized = False
        else:
            self.log_message("Gemini API 未配置，無法初始化 AI 模型。", level='warning')
            self.ai_model = None
            self.gemini_initialized = False

    def check_api_settings(self):
        """檢查並加載 API 設定 (Binance & Gemini)"""
        config_file = 'api_config.txt'
        needs_config = False
        if not os.path.exists(config_file):
            needs_config = True
            messagebox.showwarning("警告", "未找到 API 設定文件 (api_config.txt)。請進行設置。")
        else:
            # 檢查文件內容是否完整
            keys_found = {'BINANCE_API_KEY': False, 'BINANCE_API_SECRET': False, 'GOOGLE_API_KEY': False}
            try:
                with open(config_file, 'r') as f:
                    for line in f:
                        if '=' in line:
                            key = line.split('=')[0].strip()
                            if key in keys_found:
                                keys_found[key] = True
                if not all(keys_found.values()):
                     missing_keys = ", ".join([k for k, v in keys_found.items() if not v])
                     messagebox.showwarning("警告", f"API 設定文件不完整，缺少：{missing_keys}。請重新設置。")
                     needs_config = True
            except Exception as e:
                 self.log_message(f"檢查 API 設定文件時出錯: {e}", level='error')
                 needs_config = True # 出錯也要求重新配置

        if needs_config:
            self.show_api_settings() # 調用設定對話框
            # 再次檢查是否成功創建並寫入文件
            if not os.path.exists(config_file):
                messagebox.showerror("錯誤", "未設置 API 金鑰，程式無法啟動核心功能。")
                # 可以選擇退出或禁用相關功能
                # sys.exit(1)
                return # 允許繼續，但功能受限
            else:
                 # 確保新創建的文件包含所有鍵 (雖然 show_api_settings 應該已寫入)
                 pass 

        # 無論如何都嘗試加載配置到環境變數
        try:
             load_dotenv(config_file, override=True)
             self.log_message(f"已從 {config_file} 加載 API 設定。")
        except Exception as e:
             self.log_message(f"加載 {config_file} 時出錯: {e}", level='error')

    def setup_ui(self):
        """設置UI界面"""
        # 創建主框架
        self.main_frame = ttk.Frame(self.root)
        self.main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        # --- 頂部控制區域 ---
        top_control_frame = ttk.Frame(self.main_frame)
        top_control_frame.pack(fill=tk.X, padx=5, pady=5)

        # 幣種設定 (移到頂部控制區左側)
        self.create_symbol_section(top_control_frame)

        # 策略控制 (添加到頂部控制區右側)
        strategy_control_frame = ttk.Frame(top_control_frame)
        strategy_control_frame.pack(side=tk.RIGHT, padx=10)

        self.strategy_status_label = ttk.Label(strategy_control_frame, text="策略狀態：已停止", foreground="red")
        self.strategy_status_label.pack(pady=2)

        self.toggle_strategy_button = ttk.Button(strategy_control_frame, text="啟動策略", command=self.toggle_strategy)
        self.toggle_strategy_button.pack(pady=2)

        # --- 主要內容區域 (保持原有順序) ---
        self.create_info_section()
        self.create_trading_section()
        self.create_history_section() # 日誌區域現在也用於顯示策略日誌

        # --- 底部狀態列 ---
        self.create_status_bar()
    
    def create_symbol_section(self, parent_frame): # 接收父框架作為參數
        """創建幣種設定區域"""
        symbol_frame = ttk.LabelFrame(parent_frame, text="幣種設定")
        symbol_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5, pady=5) # 放在左側
        
        # --- 幣種搜尋和選擇框架 --- 
        search_frame = ttk.Frame(symbol_frame)
        search_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # 搜尋標籤
        ttk.Label(search_frame, text="搜尋幣種:").pack(side=tk.LEFT, padx=(0, 2)) # 減少右邊距
        
        # 搜尋輸入框 (移除 fill=tk.X 和 expand=True)
        self.search_var = tk.StringVar()
        self.search_var.trace('w', self.filter_symbols)
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var, width=15) # 設置固定寬度
        self.search_entry.pack(side=tk.LEFT, padx=(0, 5)) # 增加右邊距
        
        # 選擇標籤
        ttk.Label(search_frame, text="選擇幣種:").pack(side=tk.LEFT, padx=(5, 2)) # 增加左邊距
        
        # 選擇下拉框 (讓它填充剩餘空間)
        self.symbol_var = tk.StringVar()
        # 嘗試在初始化時設置初始值，如果 binance 對象存在
        if self.binance:
             # 使用 default_symbol
             self.symbol_var.set(self.binance.default_symbol) 
        else:
             self.symbol_var.set('ETHUSDT') # 或其他預設值
             
        self.symbol_combobox = ttk.Combobox(search_frame, textvariable=self.symbol_var,
                                               state='readonly', width=15)
        # 從 BinanceAPI 獲取幣種列表
        try:
            available_symbols = self.binance.get_all_symbols(asset_filter='USDT') if self.binance else ['ETHUSDT']
            if available_symbols:
                self.all_symbols = available_symbols # <--- 在此儲存完整列表
                self.symbol_combobox['values'] = self.all_symbols # 使用儲存的列表設置初始值
            else:
                self.all_symbols = ['ETHUSDT'] # 備選
                self.symbol_combobox['values'] = self.all_symbols 
                self.log_message("未能獲取幣種列表，使用預設值", level='warning')
        except Exception as e:
            self.log_message(f"獲取幣種列表失敗: {e}", level='error')
            self.all_symbols = ['ETHUSDT'] # 出錯時也要有預設值
            self.symbol_combobox['values'] = self.all_symbols
        
        self.symbol_combobox.pack(side=tk.LEFT, padx=(0, 5), fill=tk.X, expand=True) # 讓下拉框填充
        self.symbol_combobox.bind('<<ComboboxSelected>>', self.on_symbol_change)
        
        # --- 槓桿設定框架 --- 
        leverage_frame = ttk.Frame(symbol_frame)
        leverage_frame.pack(fill=tk.X, padx=5, pady=5)
        
        ttk.Label(leverage_frame, text="槓桿倍數:").pack(side=tk.LEFT, padx=(0, 2))
        self.leverage_var = tk.StringVar(value="20")
        self.leverage_spin = ttk.Spinbox(leverage_frame, from_=1, to=125, textvariable=self.leverage_var, width=5)
        self.leverage_spin.pack(side=tk.LEFT, padx=(0, 5))
        self.leverage_spin.bind('<Return>', self.on_leverage_change) # 按 Enter 確認修改
        self.leverage_spin.bind('<FocusOut>', self.on_leverage_change) # 失去焦點時確認修改

        # --- [移除] 通用設定（執行間隔）框架 --- 
        # general_settings_frame = ttk.Frame(symbol_frame)
        # general_settings_frame.pack(fill=tk.X, padx=5, pady=5)
        # ... (相關元件的創建代碼已被移除)

        # --- [保留] 原來的 AI 設定按鈕 (現在應直接放在 leverage_frame 或 symbol_frame 中) ---
        # 考慮將其放在 leverage_frame 的右側
        ai_settings_button = ttk.Button(leverage_frame, text="AI 數據與提示詞設定", command=self.show_ai_settings)
        ai_settings_button.pack(side=tk.RIGHT, padx=10) # 移回槓桿框架右側
    
    def create_info_section(self):
        """創建市場和帳戶資訊區域 (使用 Grid 佈局)"""
        info_frame = ttk.LabelFrame(self.main_frame, text="市場與帳戶資訊")
        info_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # 配置 grid 列的權重，讓它們可以隨窗口縮放 (可選)
        info_frame.columnconfigure(0, weight=1)
        info_frame.columnconfigure(1, weight=1)
        info_frame.columnconfigure(2, weight=1)
        info_frame.columnconfigure(3, weight=1)
        info_frame.columnconfigure(4, weight=1) # 可以根據需要調整列數和權重

        # --- 市場資訊標籤 --- 
        # 幣種 (第 0 行, 第 0 列)
        self.symbol_label = ttk.Label(info_frame, text="當前幣種: N/A", anchor=tk.W)
        self.symbol_label.grid(row=0, column=0, padx=10, pady=5, sticky=tk.W)
        
        # 價格 (第 0 行, 第 1 列)
        self.price_label = ttk.Label(info_frame, text="價格: N/A", anchor=tk.W)
        self.price_label.grid(row=0, column=1, padx=10, pady=5, sticky=tk.W)
        
        # 成交量 (第 0 行, 第 2 列)
        self.volume_label = ttk.Label(info_frame, text="24h成交量: N/A", anchor=tk.W)
        self.volume_label.grid(row=0, column=2, padx=10, pady=5, sticky=tk.W)
        
        # --- 帳戶資訊標籤 --- 
        # 餘額 (第 1 行, 第 0 列)
        self.balance_label = ttk.Label(info_frame, text="帳戶餘額 (USDT): N/A", anchor=tk.W)
        self.balance_label.grid(row=1, column=0, padx=10, pady=5, sticky=tk.W)
        
        # 盈虧 (第 1 行, 第 1 列)
        self.pnl_label = ttk.Label(info_frame, text="總未實現盈虧: N/A", anchor=tk.W)
        self.pnl_label.grid(row=1, column=1, padx=10, pady=5, sticky=tk.W)
        
        # 可以添加一個空的標籤或配置列權重來控制間距 (例如讓第3,4列佔據剩餘空間)
        #ttk.Label(info_frame, text="").grid(row=0, column=3, sticky='ew') # 佔位符
        #ttk.Label(info_frame, text="").grid(row=1, column=3, sticky='ew')

    def create_trading_section(self):
        """創建交易區域"""
        trading_frame = ttk.LabelFrame(self.main_frame, text="當前持倉")
        trading_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # 創建表格
        columns = ("交易對", "持倉數量", "開倉價格", "標記價格", "未實現盈虧", "槓桿", "持倉方向")
        self.position_tree = ttk.Treeview(trading_frame, columns=columns, show='headings')
        
        # 設置列標題
        for col in columns:
            self.position_tree.heading(col, text=col)
            self.position_tree.column(col, width=100)
        
        # 添加滾動條
        scrollbar = ttk.Scrollbar(trading_frame, orient=tk.VERTICAL, command=self.position_tree.yview)
        self.position_tree.configure(yscrollcommand=scrollbar.set)
        
        # 放置元件
        self.position_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
    
    def create_history_section(self):
        """創建訂單歷史區域"""
        history_frame = ttk.LabelFrame(self.main_frame, text="系統日誌")
        history_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.log_text = scrolledtext.ScrolledText(history_frame, height=10)
        self.log_text.pack(fill=tk.BOTH, expand=True)
    
    def create_status_bar(self):
        """創建狀態列"""
        self.status_var = tk.StringVar()
        self.status_bar = ttk.Label(self.root, textvariable=self.status_var, relief=tk.SUNKEN)
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)
    
    def update_info(self):
        """Update market information labels."""
        if not self.binance: # Check if Binance API is initialized
            # Keep labels at N/A or show an error state
            # Ensure labels exist before configuring
            if hasattr(self, 'symbol_label'): self.symbol_label.config(text="當前幣種: (API未連接)")
            if hasattr(self, 'price_label'): self.price_label.config(text="價格: N/A")
            if hasattr(self, 'volume_label'): self.volume_label.config(text="24h成交量: N/A")
            if hasattr(self, 'balance_label'): self.balance_label.config(text="帳戶餘額 (USDT): N/A")
            if hasattr(self, 'pnl_label'): self.pnl_label.config(text="總未實現盈虧: N/A")
            return # Exit if API is not ready

        try:
            # *** 獲取當前選定符號 ***
            selected_symbol = self.symbol_var.get()
            if not selected_symbol:
                 self.log_message("未選擇任何交易對，無法更新資訊。", level='warning')
                 # 可以將標籤設為提示狀態
                 if hasattr(self, 'symbol_label'): self.symbol_label.config(text="當前幣種: (未選擇)")
                 # ... 重置其他標籤 ...
                 return
                 
            # --- Update Symbol Label ---
            # *** 使用 selected_symbol 更新標籤 ***
            # self.log_message(f"DEBUG: Updating info for symbol: '{selected_symbol}'", level='debug')
            if hasattr(self, 'symbol_label'): 
                self.symbol_label.config(text=f"當前幣種: {selected_symbol}")
            else:
                 self.log_message("DEBUG: self.symbol_label not found during update.", level='warning')

            # --- Update Price ---
            # *** 將 selected_symbol 傳遞給 API 調用 ***
            price_info = self.binance.get_price(symbol=selected_symbol)
            if hasattr(self, 'price_label'):
                if price_info:
                     # 假設 get_price 返回純數字或可轉換為 float 的字符串
                    try: 
                         price_float = float(price_info)
                         self.price_label.config(text=f"價格: {price_float:.4f}") 
                    except (ValueError, TypeError):
                         self.price_label.config(text="價格: (錯誤格式)")
                         self.log_message(f"無法將價格信息 '{price_info}' 轉換為浮點數", level='warning')
                else:
                    self.price_label.config(text="價格: N/A")

            # --- Update 24h Volume ---
            # *** 將 selected_symbol 傳遞給 API 調用 ***
            ticker_info = self.binance.get_ticker(symbol=selected_symbol)
            if hasattr(self, 'volume_label'):
                if ticker_info and isinstance(ticker_info, dict):
                    volume_24h = float(ticker_info.get('volume', 0))
                    self.volume_label.config(text=f"24h成交量: {volume_24h:.2f}")
                else:
                    self.volume_label.config(text="24h成交量: N/A")

            # --- Update Account Balance (餘額通常與幣種無關) ---
            balance_info = self.binance.get_futures_account_balance()
            usdt_balance = "N/A"
            if balance_info:
                for asset in balance_info:
                    if asset.get('asset') == 'USDT':
                        usdt_balance = f"{float(asset.get('balance', 0)):.2f}"
                        break
            if hasattr(self, 'balance_label'):
                self.balance_label.config(text=f"帳戶餘額 (USDT): {usdt_balance}")

            # --- Update Total PnL --- 
            # *** 將 selected_symbol 傳遞給 API 調用 ***
            positions = []
            try:
                 if hasattr(self.binance, 'get_position_info'):
                      # 假設 get_position_info 返回所有持倉或可按 symbol 過濾
                      all_positions = self.binance.get_position_info() # 或者 get_position_info(symbol=selected_symbol)
                      # 需要根據 get_position_info 的實際返回格式調整過濾邏輯
                      if isinstance(all_positions, list):
                           positions = [p for p in all_positions if p.get('symbol') == selected_symbol]
                      elif isinstance(all_positions, dict) and all_positions.get('symbol') == selected_symbol:
                           positions = [all_positions] # 構造成列表
                 else:
                      positions = self.binance.get_open_futures_orders(symbol=selected_symbol)
                      # ... (備選邏輯) ...
            except Exception as pos_err:
                 # ... (錯誤處理) ...
                 self.log_message(f"獲取持倉信息失敗: {pos_err}", level='warning')
                 
            # --- 將 PNL 計算移出 except 塊 --- 
            total_pnl = 0.0
            if positions:
                 # PNL 計算應基於 selected_symbol 的持倉
                 total_pnl = sum(float(pos.get('unRealizedProfit', 0)) for pos in positions if float(pos.get('positionAmt', 0)) != 0)
                 # 注意：上面這行假設 positions 列表已經只包含 selected_symbol 的數據

            if hasattr(self, 'pnl_label'):
                # *** 使用 selected_symbol 更新標籤 ***
                self.pnl_label.config(text=f"總未實現盈虧 ({selected_symbol}): {total_pnl:.4f}")

        except Exception as e:
            self.log_message(f"更新資訊時發生錯誤: {e}", level='error')
            import traceback
            self.log_message(traceback.format_exc(), level='error') # Log full traceback
            # Optionally reset labels to N/A on error
            if hasattr(self, 'symbol_label'): self.symbol_label.config(text=f"當前幣種: (錯誤)")
            if hasattr(self, 'price_label'): self.price_label.config(text="價格: (錯誤)")
            if hasattr(self, 'volume_label'): self.volume_label.config(text="24h成交量: (錯誤)")
    
    def on_symbol_change(self, event):
        """處理交易對變更事件"""
        try:
            new_symbol = self.symbol_var.get()
            # 移除不存在的 set_symbol 調用
            # self.binance.set_symbol(new_symbol) 
            # self.binance.default_symbol = new_symbol # 也不應該直接修改 default_symbol
            
            self.log_message(f"用戶選擇切換至 {new_symbol}")
            # 更新資訊區域以反映新選擇
            self.update_info() 
            # 可以選擇性地清除舊的持倉表格或日誌
            # self.position_tree.delete(*self.position_tree.get_children())
        except Exception as e:
            self.log_message(f"切換幣種時發生錯誤: {e}", level='error')
    
    def on_leverage_change(self, event):
        """處理槓桿變更"""
        try:
            new_leverage = int(self.leverage_var.get())
            self.binance.change_futures_leverage(new_leverage)
            self.log_message(f"槓桿已修改為 {new_leverage}x")
        except Exception as e:
            self.log_message(f"修改槓桿失敗: {str(e)}")
    
    def show_api_settings(self):
        """顯示API設定對話框 (包含 Gemini Key)"""
        dialog = tk.Toplevel(self.root)
        dialog.title("API 設定")
        dialog.geometry("450x300") # 稍微調大
        dialog.transient(self.root) # 設置為根窗口的臨時窗口
        dialog.grab_set() # 鎖定焦點

        # 嘗試加載現有值 (如果有的話)
        current_config = {}
        config_file = 'api_config.txt'
        if os.path.exists(config_file):
            try:
                 with open(config_file, 'r') as f:
                     for line in f:
                         if '=' in line:
                             key, value = line.strip().split('=', 1)
                             current_config[key] = value
            except Exception as e:
                 print(f"讀取現有 API 配置時出錯: {e}")

        frame = ttk.Frame(dialog, padding="10")
        frame.pack(expand=True, fill=tk.BOTH)

        ttk.Label(frame, text="Binance API Key:").grid(row=0, column=0, padx=5, pady=5, sticky=tk.W)
        binance_api_key_entry = ttk.Entry(frame, show="*", width=40)
        binance_api_key_entry.grid(row=0, column=1, padx=5, pady=5)
        binance_api_key_entry.insert(0, current_config.get('BINANCE_API_KEY', ''))

        ttk.Label(frame, text="Binance API Secret:").grid(row=1, column=0, padx=5, pady=5, sticky=tk.W)
        binance_api_secret_entry = ttk.Entry(frame, show="*", width=40)
        binance_api_secret_entry.grid(row=1, column=1, padx=5, pady=5)
        binance_api_secret_entry.insert(0, current_config.get('BINANCE_API_SECRET', ''))

        ttk.Label(frame, text="Google API Key (Gemini):").grid(row=2, column=0, padx=5, pady=5, sticky=tk.W)
        google_api_key_entry = ttk.Entry(frame, show="*", width=40)
        google_api_key_entry.grid(row=2, column=1, padx=5, pady=5)
        google_api_key_entry.insert(0, current_config.get('GOOGLE_API_KEY', ''))

        # --- 保存按鈕的回調函數 --- 
        def save_settings_action():
            binance_key = binance_api_key_entry.get().strip()
            binance_secret = binance_api_secret_entry.get().strip()
            google_key = google_api_key_entry.get().strip()

            if not binance_key or not binance_secret or not google_key:
                messagebox.showerror("錯誤", "所有 API 金鑰欄位都不能為空！", parent=dialog)
                return

            try:
                with open(config_file, 'w') as f:
                    f.write(f'BINANCE_API_KEY={binance_key}\n')
                    f.write(f'BINANCE_API_SECRET={binance_secret}\n')
                    f.write(f'GOOGLE_API_KEY={google_key}\n')
                
                load_dotenv(config_file, override=True)
                self.log_message("API 設定已保存並重新加載。")
                
                # 重置標記，強制重新配置和初始化
                self.gemini_configured = False 
                self.gemini_initialized = False
                self.ai_model = None # 清除舊模型實例
                
                self._configure_gemini() 
                self._initialize_ai_model()
                
                messagebox.showinfo("成功", "API 設定已成功保存！", parent=dialog)
                dialog.destroy()
                
                # 提示用戶可能需要重啟以使 Binance API 生效 (如果之前失敗)
                if not self.binance:
                     messagebox.showinfo("提示", "Binance API 金鑰已更新，部分功能可能需要重新啟動應用程式才能生效。", parent=self.root)
                     
            except Exception as e:
                messagebox.showerror("錯誤", f"保存設定時發生錯誤：{str(e)}", parent=dialog)

        # --- 按鈕 --- 
        button_frame = ttk.Frame(frame)
        button_frame.grid(row=3, column=0, columnspan=2, pady=15)

        save_button = ttk.Button(button_frame, text="保存設定", command=save_settings_action)
        save_button.pack(side=tk.LEFT, padx=10)

        cancel_button = ttk.Button(button_frame, text="取消", command=dialog.destroy)
        cancel_button.pack(side=tk.LEFT, padx=10)
        
        # --- 讓對話框等待 --- 
        dialog.wait_window()

    def log_message(self, message, level='info'):
        """添加日誌訊息到 UI 並打印"""
        # print(f"[{level.upper()}] {message}") # 打印到控制台以便調試執行緒
        current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_entry = f"[{current_time}] [{level.upper()}] {message}\n" 

        # 使用 `after`確保 UI 更新在主執行緒中執行
        def update_log_text():
             # 增加檢查 self.log_text 是否存在的健壯性
             if hasattr(self, 'log_text') and self.log_text and self.log_text.winfo_exists():
                 try:
                    self.log_text.config(state=tk.NORMAL) # 啟用編輯
                    self.log_text.insert(tk.END, log_entry)
                    self.log_text.see(tk.END) # 自動滾動
                    self.log_text.config(state=tk.DISABLED) # 禁用編輯
                 except tk.TclError as e:
                     print(f"Error updating log text widget: {e}") # 捕獲可能的 Tcl 錯誤
             else:
                 # 如果 log_text 不可用，則打印到控制台作為備份
                 print(log_entry.strip()) 

        # 確保 root 存在且未被銷毀
        if hasattr(self, 'root') and self.root.winfo_exists(): 
            try:
                 self.root.after(0, update_log_text)
            except tk.TclError as e:
                 print(f"Error scheduling log update with 'after': {e}")
                 # 如果調度失敗，直接打印
                 print(log_entry.strip())
        else:
             # 如果 root 不存在，直接打印
             print(log_entry.strip())
    
    def update_status(self, message, timeout=0):
        """更新狀態列"""
        self.status_var.set(message)
        if timeout > 0:
            self.root.after(timeout, lambda: self.status_var.set(""))
    
    def start_update_timer(self):
        """啟動 UI 定時更新"""
        try:
            self.update_info()
        except Exception as e:
            self.log_message(f"UI 更新錯誤: {e}", level='error')
        finally:
            # 確保即使 update_info 出錯，下一次更新也會被調度
             if hasattr(self, 'root') and self.root.winfo_exists():
                 self.root.after(5000, self.start_update_timer) # 每5秒更新一次

    def filter_symbols(self, *args):
        """根據搜尋文字過濾幣種列表，並自動選中第一個結果。"""
        search_text = self.search_var.get().upper()
        if search_text:
            filtered_symbols = [symbol for symbol in self.all_symbols if search_text in symbol]
        else:
            filtered_symbols = self.all_symbols
            
        # 更新下拉列表的值
        self.symbol_combobox['values'] = filtered_symbols

        # --- 新增：自動選擇第一個匹配項 --- 
        if filtered_symbols:
            # 設置 Combobox 的當前值為過濾後的第一個符號
            # 這會更新顯示，但不會觸發 on_symbol_change (除非用戶之後手動選擇)
            self.symbol_var.set(filtered_symbols[0])
        else:
            # 如果沒有匹配項，清空當前選擇，表示沒有匹配
            self.symbol_var.set('') # 清空選擇

    def _load_ai_prompt_settings(self):
        """從 ai_prompts.json 加載完整的 AI 提示詞相關設定"""
        try:
            if os.path.exists('ai_prompts.json'):
                with open('ai_prompts.json', 'r', encoding='utf-8') as f:
                    self.ai_settings = json.load(f) # 加載完整設定到 self.ai_settings
                self.log_message("已加載 AI 提示詞設定", level='debug')
            else:
                self.log_message("未找到 ai_prompts.json，將使用預設設定", level='debug')
                self.ai_settings = {} # 確保是空字典
        except Exception as e:
            self.log_message(f"加載 ai_prompts.json 時出錯: {e}", level='error')
            self.ai_settings = {} # 出錯時使用空字典
            
    def show_ai_settings(self):
        """顯示 AI 提示詞設定對話框 (包含完整模板編輯 和 **執行間隔設定**) """
        dialog = tk.Toplevel(self.root)
        dialog.title("AI 數據、提示詞與間隔設定") # 修改標題
        dialog.geometry("1200x850") 
        dialog.transient(self.root) 
        dialog.grab_set() 
        
        main_frame = ttk.Frame(dialog)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        settings_frame = ttk.Frame(main_frame)
        settings_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        left_frame = ttk.Frame(settings_frame)
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5)
        right_frame = ttk.Frame(settings_frame)
        right_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5)
        
        # --- [新增] 策略執行間隔設定 (放在左側頂部) ---
        interval_settings_frame = ttk.LabelFrame(left_frame, text="策略執行設定")
        interval_settings_frame.pack(fill=tk.X, padx=5, pady=(5, 10)) # 增加底部間距
        
        interval_controls_frame = ttk.Frame(interval_settings_frame) # 內部框架方便佈局
        interval_controls_frame.pack(fill=tk.X, padx=5, pady=5)
        
        ttk.Label(interval_controls_frame, text="執行間隔 (秒):").pack(side=tk.LEFT, padx=(0, 2))
        # 使用 self.strategy_interval_var
        interval_entry_dialog = ttk.Entry(interval_controls_frame, textvariable=self.strategy_interval_var, width=5)
        interval_entry_dialog.pack(side=tk.LEFT, padx=(0, 5))
        
        # 注意：保存按鈕現在觸發 _save_general_settings
        save_interval_button_dialog = ttk.Button(interval_controls_frame, text="保存間隔設定", 
                                                 command=self._save_general_settings) 
        save_interval_button_dialog.pack(side=tk.LEFT, padx=5)
        
        # --- 左側：K線週期、數量、技術指標設定 (保持不變，但放在 interval_settings_frame 下方) --- 
        kline_frame = ttk.LabelFrame(left_frame, text="數據設定") 
        kline_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5) 
        ttk.Label(kline_frame, text="選擇K線週期及數量:").pack(padx=5, pady=2, anchor=tk.W)
        periods_frame = ttk.Frame(kline_frame)
        periods_frame.pack(fill=tk.X, padx=5, pady=2)
        available_periods = ['1m', '3m', '5m', '15m', '30m', '1h', '2h', '4h', '6h', '8h', '12h', '1d', '3d', '1w', '1M']
        kline_vars = {}
        kline_count_vars = {}
        DEFAULT_KLINE_COUNT = 20
        
        indicator_vars = {}
        template_editor_widget = None 
        preview_text_widget = None 
        
        def update_prompt_preview():
            if template_editor_widget is None or preview_text_widget is None: return
            
            # 獲取當前模板編輯器的內容
            current_template_text = template_editor_widget.get('1.0', tk.END).strip()
            
            # 獲取左側選擇
            selected_periods = [p for p, v in kline_vars.items() if v.get()]
            selected_indicators = [i for i, v in indicator_vars.items() if v.get()]
            counts_preview = {p: v.get() for p, v in kline_count_vars.items() if kline_vars.get(p, tk.BooleanVar(value=False)).get()}

            preview_content = "--- 模板預覽 (當前編輯內容) ---\n"
            preview_content += current_template_text
            preview_content += "\n\n--- 數據格式預覽 (基於左側選擇) ---\n"

            if selected_periods:
                preview_content += "將包含的 K 線數據範例:\n"
                # 為每個選中的週期生成一個簡化的 JSON 數據範例
                for period in selected_periods:
                    count = counts_preview.get(period, DEFAULT_KLINE_COUNT)
                    preview_content += f"**{period} K線 (最近 {count} 條):**\n"
                    # 創建一個模擬的單行數據範例
                    example_data = {'time': 'YYYY-MM-DD HH:MM:SS', 'open': 100.0, 'high': 105.0, 'low': 95.0, 'close': 102.0, 'volume': 1000.0}
                    # 添加選擇的指標範例值
                    for indicator in selected_indicators:
                         # 簡單處理指標名稱
                         if indicator == 'MACD':
                              example_data['MACD'] = 0.5 
                         elif indicator.startswith('MA') or indicator.startswith('EMA'):
                              example_data[indicator] = 101.0
                         elif indicator.startswith('RSI'):
                              example_data[indicator] = 50.0
                         elif indicator == 'BOLL':
                              example_data[f'BBL_{DEFAULT_KLINE_COUNT}'] = 90.0
                              example_data[f'BBM_{DEFAULT_KLINE_COUNT}'] = 100.0
                              example_data[f'BBU_{DEFAULT_KLINE_COUNT}'] = 110.0
                         elif indicator == 'KDJ':
                              example_data['K'] = 60.0
                              example_data['D'] = 55.0
                              example_data['J'] = 70.0
                         elif indicator == 'ATR':
                              example_data['ATR'] = 5.0
                    
                    example_json = json.dumps([example_data] * min(count, 2), indent=None, ensure_ascii=False) # 顯示最多2行範例
                    preview_content += f"{example_json}\n"
                preview_content += "\n"
            else:
                preview_content += "(未選擇任何 K 線週期)\n\n"
                
            if selected_indicators:
                 preview_content += "將計算的技術指標 (基於所選週期):\n - " + "\n - ".join(selected_indicators) + "\n"
            else:
                 preview_content += "(未選擇任何技術指標)\n"

            try:
                preview_text_widget.config(state=tk.NORMAL) 
                preview_text_widget.delete('1.0', tk.END)
                preview_text_widget.insert('1.0', preview_content)
                preview_text_widget.config(state=tk.DISABLED) 
            except tk.TclError:
                pass 

        # --- 創建 K 線週期和數量輸入框 --- 
        num_columns = 4
        for i, period in enumerate(available_periods):
            row = i // num_columns
            col_base = (i % num_columns) * 2
            period_var = tk.BooleanVar(value=False)
            kline_vars[period] = period_var
            cb = ttk.Checkbutton(periods_frame, text=period, variable=period_var)
            cb.grid(row=row, column=col_base, padx=(5, 0), sticky=tk.W)
            period_var.trace_add("write", lambda *args: update_prompt_preview()) 
            count_var = tk.IntVar(value=DEFAULT_KLINE_COUNT)
            kline_count_vars[period] = count_var
            count_spinbox = ttk.Spinbox(periods_frame, from_=5, to=500, increment=5, 
                                        textvariable=count_var, width=4)
            count_spinbox.grid(row=row, column=col_base + 1, padx=(0, 5), sticky=tk.W)
            count_var.trace_add("write", lambda *args: update_prompt_preview())

        # --- 技術指標選擇 --- 
        ttk.Label(kline_frame, text="選擇技術指標:").pack(padx=5, pady=5, anchor=tk.W)
        indicators_frame = ttk.Frame(kline_frame)
        indicators_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=2) 
        available_indicators = {
            'MA': ['MA5', 'MA10', 'MA20', 'MA60'], 'MACD': ['MACD'], 'RSI': ['RSI'], 'KDJ': ['KDJ'],
            'BOLL': ['BOLL'], '成交量': ['Volume'], 'ATR': ['ATR'], 'EMA': ['EMA5', 'EMA10', 'EMA20', 'EMA60']
        }
        col_count = 0
        for category, indicators in available_indicators.items():
            category_frame = ttk.LabelFrame(indicators_frame, text=category)
            category_frame.grid(row=0, column=col_count, padx=5, pady=2, sticky=tk.N) 
            for indicator in indicators:
                var = tk.BooleanVar(value=False)
                indicator_vars[indicator] = var
                cb = ttk.Checkbutton(category_frame, text=indicator, variable=var)
                cb.pack(anchor=tk.W)
                var.trace_add("write", lambda *args: update_prompt_preview()) 
            col_count += 1
            
        # --- 右側：主模板編輯區域 --- 
        template_edit_frame = ttk.LabelFrame(right_frame, text="提示詞模板編輯")
        template_edit_frame.pack(fill=tk.BOTH, expand=True)
        
        # 創建主模板編輯器
        template_editor_widget = scrolledtext.ScrolledText(template_edit_frame, height=15, wrap=tk.WORD) # 增加高度
        template_editor_widget.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        template_editor_widget.bind("<KeyRelease>", lambda event: update_prompt_preview()) # 綁定更新預覽
        
        # --- 底部：預覽區域 --- 
        preview_frame = ttk.LabelFrame(main_frame, text="預覽") # 修改標題
        preview_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        preview_text_widget = scrolledtext.ScrolledText(preview_frame, height=10, wrap=tk.WORD, state=tk.DISABLED) # 增加高度 
        preview_text_widget.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # --- 按鈕區域 --- 
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X, pady=5) 
        
        def save_ai_settings_action(): 
            """保存 AI 相關設定（數據選項和模板）"""
            try:
                selected_periods_save = [p for p, v in kline_vars.items() if v.get()]
                selected_indicators_save = [i for i, v in indicator_vars.items() if v.get()]
                kline_counts_save = {p: v.get() for p, v in kline_count_vars.items()}
                edited_template_text = template_editor_widget.get('1.0', tk.END).strip()
                
                self.prompt_template.template = edited_template_text 
                self.prompt_template.save_template(edited_template_text)
                
                settings_to_save = {
                    'kline_periods': selected_periods_save,
                    'indicators': selected_indicators_save,
                    'kline_counts_by_period': kline_counts_save 
                }
                
                # --- 注意：只更新 AI 數據設定，不覆蓋通用設定 --- 
                current_config = {} 
                if os.path.exists('ai_prompts.json'):
                    try:
                        with open('ai_prompts.json', 'r', encoding='utf-8') as f:
                             current_config = json.load(f)
                    except json.JSONDecodeError:
                         pass # 文件存在但格式錯誤，忽略舊內容
                
                # 合併：保留通用設定，更新 AI 數據設定
                current_config.update(settings_to_save)
                
                with open('ai_prompts.json', 'w', encoding='utf-8') as f:
                    json.dump(current_config, f, ensure_ascii=False, indent=4)
                
                self.ai_settings = current_config # 更新內存中的完整設定
                self.log_message("AI 數據與提示詞設定已保存") 
                messagebox.showinfo("成功", "AI 數據與提示詞設定已保存！", parent=dialog)
            except Exception as e:
                messagebox.showerror("錯誤", f"保存 AI 設定時發生錯誤：{str(e)}", parent=dialog)
        
        def load_settings_action(): 
            """載入 AI 設定（數據選項和模板）"""
            try:
                # --- 注意：從 self.ai_settings 讀取 (它應該包含合併後的設定) ---
                prompts_config = self.ai_settings 
                
                selected_periods_load = prompts_config.get('kline_periods', [])
                for period, var in kline_vars.items(): var.set(period in selected_periods_load)
                selected_indicators_load = prompts_config.get('indicators', [])
                for indicator, var in indicator_vars.items(): var.set(indicator in selected_indicators_load)
                loaded_counts = prompts_config.get('kline_counts_by_period', {}) 
                for period, var in kline_count_vars.items(): var.set(loaded_counts.get(period, DEFAULT_KLINE_COUNT))
                
                current_template = self.prompt_template.get_template()
                template_editor_widget.delete('1.0', tk.END)
                template_editor_widget.insert('1.0', current_template)
                update_prompt_preview()
            except Exception as e:
                messagebox.showerror("錯誤", f"載入設定時發生錯誤：{str(e)}", parent=dialog)
        
        # 按鈕
        ttk.Button(button_frame, text="載入數據/模板", command=load_settings_action).pack(side=tk.LEFT, padx=5)
        # 保存按鈕現在只保存 AI 數據和模板
        ttk.Button(button_frame, text="保存數據/模板", command=save_ai_settings_action).pack(side=tk.LEFT, padx=10) 
        ttk.Button(button_frame, text="關閉", command=dialog.destroy).pack(side=tk.RIGHT, padx=5)
        load_settings_action()

    def toggle_strategy(self):
        """啟動或停止 AI 策略"""
        # 確保 binance 和 ai_model 都已初始化
        if not self.binance:
            messagebox.showwarning("警告", "Binance API 未成功初始化，無法啟動策略。")
            return
        if not self.ai_model:
            messagebox.showwarning("警告", "AI 模型未初始化或 Google API Key 未配置，無法啟動策略。")
            return

        if self.strategy_running:
            # --- 停止策略 ---
            self.strategy_running = False
            if hasattr(self, 'toggle_strategy_button'): # 檢查按鈕是否存在
                self.toggle_strategy_button.config(text="啟動策略")
            if hasattr(self, 'strategy_status_label'): # 檢查標籤是否存在
                self.strategy_status_label.config(text="策略狀態：正在停止...", foreground="orange")
            self.log_message("正在停止 AI 策略...")
            # 這裡不直接 join，避免卡住 UI，執行緒會在下一輪循環檢查 self.strategy_running
            if hasattr(self, 'strategy_status_label'): 
                 self.strategy_status_label.config(text="策略狀態：已停止", foreground="red")
            self.log_message("AI 策略已停止。")
        else:
            # --- 啟動策略 ---
            self.strategy_running = True
            if hasattr(self, 'toggle_strategy_button'):
                self.toggle_strategy_button.config(text="停止策略")
            if hasattr(self, 'strategy_status_label'):
                self.strategy_status_label.config(text="策略狀態：運行中", foreground="green")
            self.log_message("正在啟動 AI 策略...")
            # 創建並啟動新執行緒
            self.strategy_thread = threading.Thread(target=self.strategy_loop, daemon=True)
            self.strategy_thread.start()
            self.log_message(f"AI 策略已啟動，執行間隔：{self.strategy_interval_seconds} 秒。")

    def strategy_loop(self):
        """策略執行的主循環，運行在單獨執行緒中"""
        while self.strategy_running:
            start_cycle_time = time.time()
            try:
                # 確保在調用 run_strategy_cycle 前，相關資源仍然有效
                if not self.binance or not self.ai_model or not self.prompt_template or not self.ai_handler or not self.technical_indicators:
                     self.log_message("策略執行所需組件未完全初始化，跳過本次循環。", level='warning')
                     time.sleep(self.strategy_interval_seconds) # 等待一段時間再試
                     continue 
                     
                self.run_strategy_cycle()
            except Exception as cycle_err:
                self.log_message(f"策略循環錯誤: {cycle_err}", level='error') 
                import traceback
                self.log_message(traceback.format_exc(), level='error') 
            finally:
                end_cycle_time = time.time()
                elapsed_time = end_cycle_time - start_cycle_time
                
                # *** 添加錯誤處理來獲取和驗證時間間隔 ***
                current_interval = 300 # 預設值
                try:
                     interval_str = self.strategy_interval_var.get()
                     current_interval = int(interval_str)
                     if current_interval <= 0:
                         self.log_message(f"策略間隔必須為正數，收到 '{interval_str}'，使用預設值 {current_interval} 秒", level='warning')
                         current_interval = 300 # 重置為預設值
                         self.strategy_interval_var.set(str(current_interval)) # 更新 UI 顯示
                except (ValueError, TypeError):
                     self.log_message(f"策略間隔輸入無效 ('{self.strategy_interval_var.get()}')，使用預設值 {current_interval} 秒", level='warning')
                     # 更新 UI 顯示為當前使用的預設值
                     self.strategy_interval_var.set(str(current_interval))
                     
                wait_time = max(0, current_interval - elapsed_time)
                self.log_message(f"策略週期耗時: {elapsed_time:.2f} 秒。目標間隔: {current_interval} 秒。將等待 {wait_time:.2f} 秒。", level='debug')
                
                wait_start_time = time.time()
                while time.time() - wait_start_time < wait_time:
                    if not self.strategy_running:
                        break 
                    time.sleep(0.5)
                    
            if not self.strategy_running:
                break

    def run_strategy_cycle(self):
        """執行策略循環，包含用戶選擇的週期和指標"""
        if not self.binance or not self.ai_model or not self.prompt_template or not self.ai_handler or not self.technical_indicators:
            self.log_message("策略執行所需組件未完全初始化，跳過本次循環。", level='warning')
            return # 直接返回，避免後續錯誤
            
        try:
            # 1. 讀取用戶設定和當前符號
            selected_periods = self.ai_settings.get('kline_periods', [])
            selected_indicators = self.ai_settings.get('indicators', [])
            kline_counts_to_use = self.ai_settings.get('kline_counts_by_period', {}) 
            # *** 獲取當前選定符號 ***
            selected_symbol = self.symbol_var.get()
            if not selected_symbol:
                 self.log_message("策略循環：未選擇交易對，跳過執行。", level='warning')
                 return
                 
            self.log_message(f"===== 開始分析週期: {selected_symbol} ({', '.join(selected_periods)}) ====")
            
            # 2. 獲取當前價格
            # *** 傳遞 selected_symbol ***
            current_price = float(self.binance.get_price(symbol=selected_symbol))
            
            # 3. 獲取 K 線數據並計算指標 (調用 TechnicalIndicators)
            self.log_message(f"正在獲取 {', '.join(selected_periods)} 週期 K 線並計算指標: {', '.join(selected_indicators) if selected_indicators else '無'}...", level='debug')
            try:
                # *** 核心改動：調用 TechnicalIndicators 的方法 ***
                # 這個方法需要我們在 calculate_indicators.py 中實現
                kline_data_dfs = self.technical_indicators.get_klines_with_indicators(
                    symbol=selected_symbol, 
                    periods=selected_periods, 
                    indicators=selected_indicators
                    # 可能還需要傳遞 K 線數量限制，或者在 get_klines_with_indicators 內部處理
                ) 
                self.log_message(f"成功獲取 K 線和指標數據。", level='debug')
            except Exception as tech_err:
                self.log_message(f"獲取 K 線或計算指標時出錯: {tech_err}", level='error')
                import traceback
                self.log_message(traceback.format_exc(), level='error')
                kline_data_dfs = {p: pd.DataFrame() for p in selected_periods} # 出錯時提供空 DataFrame

            # 4. 獲取訂單歷史和持倉信息
            # *** 傳遞 selected_symbol ***
            order_history = self.binance.get_futures_order_history(symbol=selected_symbol)
            # *** 傳遞 selected_symbol (並使用正確的方法獲取持倉) ***
            position_info = None # 初始化
            try:
                 if hasattr(self.binance, 'get_position_info'):
                      positions = self.binance.get_position_info(symbol=selected_symbol)
                      # 假設 get_position_info 返回列表，取第一個非零持倉
                      if isinstance(positions, list):
                           for pos in positions:
                                if float(pos.get('positionAmt', 0)) != 0:
                                     position_info = pos
                                     break
                      elif isinstance(positions, dict) and float(positions.get('positionAmt', 0)) != 0:
                           position_info = positions # 如果直接返回字典
                 else:
                      self.log_message("BinanceAPI 缺少 get_position_info 方法，無法準確獲取持倉。", level='warning')
            except Exception as pos_err:
                 self.log_message(f"執行策略時獲取持倉信息失敗: {pos_err}", level='warning')
                 
            # 5. 生成提示詞
            # *** 傳遞 selected_symbol ***
            prompt = self.prompt_template.format_prompt(
                symbol=selected_symbol,
                current_price=current_price,
                kline_data=kline_data_dfs,
                kline_counts_by_period=kline_counts_to_use, 
                order_history=order_history,
                position_info=position_info
            )
            
            # 6. 保存提示詞
            try:
                os.makedirs(PROMPT_LOG_DIR, exist_ok=True)
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                prompt_filename = os.path.join(PROMPT_LOG_DIR, f"prompt_{selected_symbol}.txt") # 文件名加入幣種
                with open(prompt_filename, 'w', encoding='utf-8') as f:
                    f.write(prompt)
                self.log_message(f"提示詞已保存至: {prompt_filename}", level='debug')
            except Exception as save_err:
                self.log_message(f"保存提示詞時發生錯誤: {save_err}", level='error')
            
            # 7. 調用 AI 並獲取回覆
            response = self.ask_gemini(prompt)
            
            # 8. 解析並執行 AI 回覆
            action_data = self.ai_handler.parse_response(response) if self.ai_handler else None
            if action_data:
                # *** 將 selected_symbol 傳遞給 execute_action ***
                success = self.ai_handler.execute_action(action_data, symbol=selected_symbol)
                if success:
                    self.log_message(f"成功執行 AI 建議的操作: {action_data.get('action', '')}", level='info') 
                else:
                    self.log_message(f"執行 AI 建議的操作失敗: {action_data.get('action', '')}", level='error')
            elif response:
                self.log_message("無法解析 AI 回覆", level='error')
                self.log_message(f"-- 原始 AI 回應 Start --\n{response}\n-- 原始 AI 回應 End --", level='error')
            else:
                 self.log_message("AI 未返回任何回應內容", level='error')
                
        except Exception as e:
            self.log_message(f"執行策略循環時發生嚴重錯誤: {e}", level='critical')
            import traceback
            self.log_message(traceback.format_exc(), level='critical')
            
    def ask_gemini(self, prompt: str) -> Optional[str]:
        """向 Gemini API 發送提示詞並獲取回覆"""
        if not self.ai_model:
            self.log_message("[警告] AI 模型未初始化，無法發送提示詞。", level='warning')
            return None
        
        self.log_message("  - 正在調用 Gemini API...", level='debug')
        ai_response_text = None
        try:
            start_time = time.time()
            response = self.ai_model.generate_content(prompt)
            end_time = time.time()
            self.log_message(f"  - Gemini API 調用耗時: {end_time - start_time:.2f} 秒", level='debug')

            # 處理回應
            if response.prompt_feedback and response.prompt_feedback.block_reason:
                ai_response_text = f"(內容被阻止: {response.prompt_feedback.block_reason})"
                self.log_message(f"  - [警告] Gemini 內容被阻止: {response.prompt_feedback.block_reason}", level='warning')
            elif hasattr(response, 'text'):
                ai_response_text = response.text
            elif hasattr(response, 'parts') and response.parts:
                ai_response_text = "".join(part.text for part in response.parts if hasattr(part, 'text'))
            else:
                ai_response_text = f"(收到非預期回應格式)"
                self.log_message(f"  - [警告] Gemini 返回非預期格式: {response}", level='warning')
            
            # --- 在日誌中顯示完整回應 (如果未被阻止) ---
            if not (response.prompt_feedback and response.prompt_feedback.block_reason):
                self.log_message("  - Gemini API 調用成功", level='debug')
                self.log_message("--- Gemini 回應 Start ---", level='debug') # Debug 級別
                self.log_message(ai_response_text, level='debug') # Debug 級別
                self.log_message("--- Gemini 回應 End ---", level='debug') # Debug 級別
            
        except (GoogleAPICallError, RetryError) as e:
            self.log_message(f"  - [錯誤] 調用 Gemini API 時發生錯誤: {e}", level='error')
            ai_response_text = f"(Gemini API 調用錯誤: {e})"
        except Exception as e:
            self.log_message(f"  - [錯誤] 處理 Gemini API 回應時發生未知錯誤: {e}", level='error')
            import traceback
            self.log_message(traceback.format_exc(), level='error') # Log traceback
            ai_response_text = f"(處理 Gemini 回應時出錯: {e})"
            
        return ai_response_text

    def on_closing(self):
        """處理窗口關閉事件"""
        if self.strategy_running:
            self.log_message("偵測到窗口關閉，正在停止策略執行緒...", level='info')
            self.strategy_running = False
            # 可以選擇等待執行緒結束，但要小心卡住 UI
            # if self.strategy_thread and self.strategy_thread.is_alive():
            #     try:
            #         self.strategy_thread.join(timeout=2) # 等待最多 2 秒
            #     except Exception as e:
            #         self.log_message(f"等待策略執行緒結束時出錯: {e}", level='error')
            # 最好是在 strategy_loop 內部更優雅地退出
            
        self.log_message("關閉應用程式", level='info')
        self.root.destroy()

    def _load_general_settings(self):
        """從 ai_prompts.json 加載通用設定 (如策略執行間隔)"""
        try:
            if os.path.exists('ai_prompts.json'):
                with open('ai_prompts.json', 'r', encoding='utf-8') as f:
                    # 嘗試加載 JSON，如果文件不包含有效 JSON 會出錯
                    config = json.load(f)
                # 獲取間隔設定，若無則用預設值
                interval = config.get('strategy_interval_seconds', 60)
                self.strategy_interval_var.set(interval) 
                self.strategy_interval_seconds = interval # 同步更新內部屬性
                self.log_message(f"已加載策略執行間隔: {interval} 秒", level='debug')
            else:
                self.log_message("未找到 ai_prompts.json，使用預設執行間隔 (60秒)", level='debug')
                # 保留IntVar的預設值
                self.strategy_interval_seconds = self.strategy_interval_var.get()
        except json.JSONDecodeError:
             self.log_message("ai_prompts.json 文件格式錯誤，無法加載執行間隔設定。", level='error')
             self.strategy_interval_seconds = self.strategy_interval_var.get()
        except Exception as e:
            self.log_message(f"加載通用設定時出錯: {e}", level='error')
            self.strategy_interval_seconds = self.strategy_interval_var.get()

    def _save_general_settings(self):
        """保存通用設定 (如策略執行間隔) 到 ai_prompts.json"""
        try:
            # 讀取現有設定，避免覆蓋 AI 提示詞相關設定
            current_config = {}
            if os.path.exists('ai_prompts.json'):
                try:
                    with open('ai_prompts.json', 'r', encoding='utf-8') as f:
                        current_config = json.load(f)
                except json.JSONDecodeError:
                     self.log_message("讀取 ai_prompts.json 以保存通用設定時發現格式錯誤，將創建新設定。", level='warning')
            
            # 更新或添加執行間隔設定
            new_interval = self.strategy_interval_var.get()
            current_config['strategy_interval_seconds'] = new_interval
            
            # 寫回文件
            with open('ai_prompts.json', 'w', encoding='utf-8') as f:
                json.dump(current_config, f, ensure_ascii=False, indent=4)
                
            # 更新內部屬性以便立即生效
            self.strategy_interval_seconds = new_interval 
            self.log_message(f"通用設定已保存，策略執行間隔更新為: {new_interval} 秒")
            messagebox.showinfo("保存成功", f"通用設定已保存，策略執行間隔更新為: {new_interval} 秒")
            
        except Exception as e:
            self.log_message(f"保存通用設定時發生錯誤: {e}", level='error')
            messagebox.showerror("保存失敗", f"保存通用設定時發生錯誤: {e}")

if __name__ == '__main__':
    root = tk.Tk()
    app = TradingUI(root)
    root.mainloop() 