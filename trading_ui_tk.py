"""Tkinter 交易介面（主進入點，精簡重寫版）。

對應舊版 ``trading_ui_tk.py``（1311 行），差異：
- UI 只負責顯示與操作，所有邏輯都在 ``aitrade`` 套件裡；
  策略迴圈跑在背景執行緒的 asyncio event loop，不阻塞介面。
- 不再讀寫明文 ``api_config.txt``：API 設定改寫 ``.env``
  （``config.update_env_file``，檔案權限 600），且 ``.env`` 已列入
  ``.gitignore``。
- 介面頂部常駐顯示目前模式（僅分析／模擬／testnet／實盤），
  預設是「模擬下單」，不會在不知情下送真實單。
- 舊版問題已修：槓桿修改現在真的有 ``change_leverage`` 可呼叫；
  槓桿上限改為 ``MAX_LEVERAGE``（預設 20），不再寫死 125。

啟動方式（專案根目錄）：
    python trading_ui_tk.py
"""

from __future__ import annotations

import asyncio
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from aitrade import load_settings
from aitrade.binance_client import BinanceClient
from aitrade.config import Settings, update_env_file
from aitrade.errors import ConfigError
from aitrade.gemini_client import GeminiClient
from aitrade.indicators import TechnicalIndicators
from aitrade.logging_config import setup_logging
from aitrade.notify import LineNotifier
from aitrade.order_store import OrderStore
from aitrade.prompts import PromptTemplate
from aitrade.strategy import StrategyRunner
from aitrade.trading_engine import TradingEngine


class AsyncRunner:
    """背景執行緒裡的 asyncio event loop，讓 Tk 主執行緒可以提交 async 任務。"""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()

    def submit(self, coro):
        """提交一個 coroutine，回傳 concurrent.futures.Future。"""
        if self._loop is None:
            raise RuntimeError("AsyncRunner 尚未啟動")
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    def stop(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5)


class TradingUI:
    def __init__(self, root: tk.Tk, settings: Settings) -> None:
        self.root = root
        self.settings = settings
        self.runner = AsyncRunner()
        self.runner.start()
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.strategy_task: asyncio.Task | None = None
        self.strategy_stop: asyncio.Event | None = None
        self.strategy_running = False
        self.client: BinanceClient | None = None
        self.gemini: GeminiClient | None = None
        self.engine: TradingEngine | None = None
        self.strategy: StrategyRunner | None = None

        self.symbol_var = tk.StringVar(value=settings.default_symbol)
        self.leverage_var = tk.IntVar(value=settings.default_leverage)
        self.interval_var = tk.IntVar(value=settings.strategy_interval_seconds)
        self._build_ui()
        self._poll_log_queue()
        self.log_message(f"模式：{self._mode_text()}（{settings.trading_mode}）")
        self.log_message("尚未連線。按「開始策略」後會先建立 Binance 連線（預設 testnet）。")

    # -- 介面 ------------------------------------------------------------
    def _mode_text(self) -> str:
        return {
            "analysis-only": "僅分析（不下單）",
            "dry-run": "模擬下單",
            "testnet": "Testnet 實單",
            "LIVE": "⚠ 實盤交易",
        }[self.settings.trading_mode]

    def _build_ui(self) -> None:
        self.root.title("AI 交易助手（重構版）")
        self.root.geometry("1000x700")
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

        mode = ttk.Label(
            self.root,
            text=f"模式：{self._mode_text()}",
            font=("Helvetica", 13, "bold"),
            foreground="red" if self.settings.is_live_trading else "green",
        )
        mode.pack(pady=5)

        top = ttk.Frame(self.root)
        top.pack(fill=tk.X, padx=10, pady=5)
        ttk.Label(top, text="交易對：").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.symbol_var, width=12).pack(side=tk.LEFT, padx=5)
        ttk.Label(top, text="槓桿：").pack(side=tk.LEFT)
        ttk.Spinbox(
            top,
            from_=1,
            to=self.settings.max_leverage,
            textvariable=self.leverage_var,
            width=5,
        ).pack(side=tk.LEFT, padx=5)
        ttk.Label(top, text=f"（上限 {self.settings.max_leverage}x）").pack(side=tk.LEFT)
        ttk.Label(top, text="間隔（秒）：").pack(side=tk.LEFT, padx=(15, 0))
        ttk.Spinbox(top, from_=10, to=3600, textvariable=self.interval_var, width=6).pack(side=tk.LEFT, padx=5)

        btns = ttk.Frame(self.root)
        btns.pack(fill=tk.X, padx=10, pady=5)
        self.start_btn = ttk.Button(btns, text="開始策略", command=self.start_strategy)
        self.start_btn.pack(side=tk.LEFT, padx=3)
        self.stop_btn = ttk.Button(btns, text="停止策略", command=self.stop_strategy, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=3)
        ttk.Button(btns, text="立即分析一次", command=self.run_once).pack(side=tk.LEFT, padx=3)
        ttk.Button(btns, text="重新整理帳戶", command=self.refresh_account).pack(side=tk.LEFT, padx=3)
        ttk.Button(btns, text="API 設定", command=self.show_api_settings).pack(side=tk.LEFT, padx=3)
        ttk.Button(btns, text="提示詞模板", command=self.show_prompt_editor).pack(side=tk.LEFT, padx=3)

        info = ttk.LabelFrame(self.root, text="帳戶 / 持倉")
        info.pack(fill=tk.X, padx=10, pady=5)
        self.info_label = ttk.Label(info, text="尚未連線", justify=tk.LEFT)
        self.info_label.pack(fill=tk.X, padx=5, pady=5)

        log_frame = ttk.LabelFrame(self.root, text="執行紀錄")
        log_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        self.log_text = scrolledtext.ScrolledText(log_frame, height=20, state=tk.DISABLED)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

    # -- 日誌 ------------------------------------------------------------
    def log_message(self, message: str) -> None:
        self.log_queue.put(message)

    def _poll_log_queue(self) -> None:
        try:
            while True:
                msg = self.log_queue.get_nowait()
                self.log_text.configure(state=tk.NORMAL)
                self.log_text.insert(tk.END, msg + "\n")
                self.log_text.see(tk.END)
                self.log_text.configure(state=tk.DISABLED)
        except queue.Empty:
            pass
        self.root.after(200, self._poll_log_queue)

    # -- 連線與策略 --------------------------------------------------------
    def _ensure_components(self) -> bool:
        """建立 Binance / Gemini / 引擎等元件；失敗回傳 False 並顯示原因。"""
        try:
            self.settings.validate_for_trading()
        except ConfigError as e:
            messagebox.showerror("設定錯誤", str(e))
            return False
        if self.client is not None:
            return True
        try:
            self.client = BinanceClient(self.settings)
            self.runner.submit(self.client.connect()).result(timeout=30)
            self.gemini = GeminiClient(self.settings)
            indicators = TechnicalIndicators(self.client)
            prompts = PromptTemplate()
            store = OrderStore(self.settings.data_dir / "order_record.json")
            self.engine = TradingEngine(self.settings, self.client, store)
            self.strategy = StrategyRunner(
                self.settings,
                self.client,
                indicators,
                self.gemini,
                prompts,
                self.engine,
                LineNotifier(self.settings),
            )
            self.log_message("Binance 連線成功，AI 與引擎已就緒。")
            self.refresh_account()
            return True
        except Exception as e:
            messagebox.showerror("連線失敗", f"建立元件失敗：{e}")
            self.log_message(f"建立元件失敗：{e}")
            self.client = None
            return False

    async def _run_strategy_loop(self) -> None:
        """在背景 event loop 內建立策略任務（由 AsyncRunner 的 loop 執行）。"""
        assert self.strategy is not None
        self.strategy_stop = asyncio.Event()
        self.strategy_task = asyncio.create_task(
            self.strategy.run_forever(self.symbol_var.get(), stop_event=self.strategy_stop, on_log=self.log_message)
        )

    def start_strategy(self) -> None:
        if self.strategy_running:
            return
        if not self._ensure_components():
            return
        self.settings.strategy_interval_seconds = self.interval_var.get()
        self.strategy_running = True
        self.start_btn.configure(state=tk.DISABLED)
        self.stop_btn.configure(state=tk.NORMAL)
        self.runner.submit(self._run_strategy_loop()).result(timeout=10)
        self.log_message(
            f"AI 策略已啟動（{self.symbol_var.get()}，每 {self.interval_var.get()} 秒，模式：{self._mode_text()}）。"
        )

    def stop_strategy(self) -> None:
        if not self.strategy_running:
            return
        self.strategy_running = False
        if self.strategy_stop is not None and self.runner._loop is not None:
            self.runner._loop.call_soon_threadsafe(self.strategy_stop.set)
        self.start_btn.configure(state=tk.NORMAL)
        self.stop_btn.configure(state=tk.DISABLED)
        self.log_message("已要求停止策略（等當前循環結束）。")

    def run_once(self) -> None:
        if not self._ensure_components() or self.strategy is None:
            return
        symbol = self.symbol_var.get()
        self.log_message(f"手動執行一次分析：{symbol}")
        self.runner.submit(self.strategy.run_cycle(symbol, on_log=self.log_message))

    def refresh_account(self) -> None:
        if self.client is None:
            self.log_message("尚未連線，無法重新整理帳戶。")
            return
        symbol = self.symbol_var.get()

        async def _refresh() -> str:
            assert self.client is not None
            price = await self.client.get_price(symbol)
            balance = await self.client.get_available_balance("USDT")
            position = await self.client.get_open_position(symbol)
            pos_text = (
                "無持倉"
                if position is None
                else (
                    f"{position.get('symbol')} {position.get('positionAmt')} @ {position.get('entryPrice')}，"
                    f"未實現盈虧 {position.get('unRealizedProfit')}，槓桿 {position.get('leverage')}x"
                )
            )
            return f"{symbol} 現價：{price}\nUSDT 可用餘額：{balance}\n持倉：{pos_text}"

        def _done(future) -> None:
            try:
                self.info_label.configure(text=future.result())
            except Exception as e:
                self.info_label.configure(text=f"重新整理失敗：{e}")

        self.runner.submit(_refresh()).add_done_callback(lambda f: self.root.after(0, _done, f))

    # -- 設定對話框 --------------------------------------------------------
    def show_api_settings(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("API 設定（存入 .env，不會被 commit）")
        fields: dict[str, tk.StringVar] = {}
        rows = [
            ("BINANCE_API_KEY", "Binance API Key"),
            ("BINANCE_API_SECRET", "Binance API Secret"),
            ("GOOGLE_API_KEY", "Google / Gemini API Key"),
            ("LINE_CHANNEL_ACCESS_TOKEN", "LINE Channel Token（選填）"),
            ("LINE_TARGET_ID", "LINE 目標 ID（選填）"),
        ]
        for i, (key, label) in enumerate(rows):
            ttk.Label(dialog, text=label).grid(row=i, column=0, sticky=tk.W, padx=8, pady=4)
            var = tk.StringVar(value="")
            ttk.Entry(dialog, textvariable=var, width=50, show="*").grid(row=i, column=1, padx=8, pady=4)
            fields[key] = var
        testnet_var = tk.BooleanVar(value=self.settings.binance_testnet)
        trading_var = tk.BooleanVar(value=self.settings.trading_enabled)
        dry_var = tk.BooleanVar(value=self.settings.dry_run)
        ttk.Checkbutton(dialog, text="使用 Binance Testnet（建議開啟）", variable=testnet_var).grid(
            row=5, column=0, columnspan=2, sticky=tk.W, padx=8
        )
        ttk.Checkbutton(dialog, text="開啟交易（關閉則只分析）", variable=trading_var).grid(
            row=6, column=0, columnspan=2, sticky=tk.W, padx=8
        )
        ttk.Checkbutton(dialog, text="模擬下單 DRY_RUN（建議開啟）", variable=dry_var).grid(
            row=7, column=0, columnspan=2, sticky=tk.W, padx=8
        )

        def save() -> None:
            updates = {k: v.get().strip() for k, v in fields.items() if v.get().strip()}
            updates["BINANCE_TESTNET"] = "true" if testnet_var.get() else "false"
            updates["TRADING_ENABLED"] = "true" if trading_var.get() else "false"
            updates["DRY_RUN"] = "true" if dry_var.get() else "false"
            update_env_file(Path(".env"), updates)
            messagebox.showinfo("已儲存", "設定已寫入 .env，請重新啟動程式生效。")
            dialog.destroy()

        ttk.Button(dialog, text="儲存", command=save).grid(row=8, column=0, columnspan=2, pady=10)

    def show_prompt_editor(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("提示詞模板（prompt_template.txt）")
        dialog.geometry("800x600")
        template = PromptTemplate()
        text = scrolledtext.ScrolledText(dialog, wrap=tk.WORD)
        text.insert(tk.END, template.get_template())
        text.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        def save() -> None:
            template.save_template(text.get("1.0", tk.END))
            messagebox.showinfo("已儲存", "提示詞模板已儲存。")
            dialog.destroy()

        ttk.Button(dialog, text="儲存", command=save).pack(pady=8)

    # -- 關閉 ------------------------------------------------------------
    def on_closing(self) -> None:
        if self.strategy_running:
            self.stop_strategy()
        if self.client is not None:
            try:
                self.runner.submit(self.client.close()).result(timeout=10)
            except Exception:
                pass
        self.runner.stop()
        self.root.destroy()


def main() -> None:
    settings = load_settings()
    setup_logging(settings)
    root = tk.Tk()
    TradingUI(root, settings)
    root.mainloop()


if __name__ == "__main__":
    main()
