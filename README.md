# ai_trade_GUI_advance — 幣安期貨 AI 交易 Agent（重構版）

用 Gemini 分析 Binance 期貨 K 線與技術指標，自動判斷開倉 / 改止損止盈 / 平倉，
並以 Tkinter 介面顯示帳戶、持倉與執行紀錄。

> ⚠️ **安全第一**：預設是 **testnet + 模擬下單 + 不開啟交易**，
> 什麼都不設定也不會送出任何真實訂單。想動真錢請先讀完
> [交易安全開關](#交易安全開關) 一節。

## 快速開始

```bash
python -m venv .venv
source .venv/bin/activate        # Windows：.venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env             # 填入自己的金鑰（只分析行情可以先不填）
python trading_ui_tk.py
```

需求：Python 3.11+。第一次啟動不需要 Binance 金鑰也可以看行情；
要 AI 分析需要 `GOOGLE_API_KEY`。

## 這次重構改了什麼（v0.2.0，2026-12-10）

原本是 2025-04-07 的單一 commit、全部寫在根目錄的平鋪檔案，
新版拆成 `aitrade` 套件：

| 模組 | 職責 |
| --- | --- |
| `aitrade/config.py` | 設定（pydantic-settings，環境變數 / `.env`） |
| `aitrade/binance_client.py` | Binance 期貨 async 客戶端（支援 testnet） |
| `aitrade/indicators.py` | 技術指標（純 pandas / numpy） |
| `aitrade/gemini_client.py` | Gemini 呼叫（`google-genai` SDK，async） |
| `aitrade/prompts.py` | 提示詞模板 |
| `aitrade/ai_response.py` | AI 回覆解析與驗證（pydantic） |
| `aitrade/trading_engine.py` | 下單唯一入口與安全關卡 |
| `aitrade/strategy.py` | 策略迴圈（行情 → 指標 → AI → 執行） |
| `aitrade/order_store.py` | 下單紀錄（`data/order_record.json`，原子寫入） |
| `aitrade/notify.py` | LINE 推播（環境變數設定） |
| `trading_ui_tk.py` | Tkinter 介面（主進入點，精簡重寫） |

### 修掉的問題

- 🔴 **寫死的 LINE Token**：`push_line_message.py` 把 LINE Channel Access
  Token 和目標 ID 寫死在程式碼裡，還 commit 上公開 GitHub。
  新版改走環境變數，未設定就跳過。**請立即到 LINE Developers 後台
  撤銷舊 token 重新發一組**——只刪檔案清不掉 git 歷史紀錄。
- 🔴 **明文金鑰檔**：舊版把 Binance 金鑰存在 `api_config.txt` 明文檔，
  GUI 還會直接寫入。已改為 `.env`（權限 600、已列入 `.gitignore`），
  並補上 `.env.example`。
- 🔴 **實盤無防護**：舊版連 `fapi.binance.com` 實盤、預設 20 倍槓桿，
  AI 回覆直接變成市價單，沒有任何確認或上限。新版預設 testnet +
  模擬下單 + 不開啟交易（見下節）。
- 🟠 **缺依賴**：`pandas_ta`、`loguru` 有 import 但沒寫進
  `requirements.txt`，新環境裝完直接 ImportError。
  新版指標改用 pandas / numpy 手算，`pandas_ta`（已停止維護）已移除。
- 🟠 **跑不起來的檔案**：`trading_ui.py`（PyQt6）、`gemini_api.py`、
  `test.py` 都 import 這個 repo 沒有的 `prompt_v3`。
  PyQt6 版移至 `legacy/` 備查；`gemini_api.py` 由新版 `gemini_client.py`
  取代；`test.py`（原本只是手動測試腳本）由 `tests/` 取代。
- 🟠 **`change_leverage` 不存在**：Tk 介面改槓桿會呼叫
  `binance.change_futures_leverage`，但舊 `BinanceAPI` 沒有這個方法，
  一調就 AttributeError。已補上。
- 🟠 **方法名誤導**：舊版 `get_open_futures_orders` 回傳的是持倉不是訂單，
  已改名 `get_open_positions`。
- 🟠 **Gemini 限速寫錯**：「每日上限 60 次」但程式每 60 秒重置，
  實際等於每分鐘 60 次；SDK 也從已棄用的 `google-generativeai 0.3.2`
  換成 `google-genai`。新版是正確的每分鐘上限（預設 15 RPM）。
- 🟠 **環境變數名稱三種寫法**：CLI 版用 `binance_api`、`gemini_api_key`，
  GUI 版用 `api_config.txt`，Tk 版用 `GOOGLE_API_KEY`。
  新版統一為 `BINANCE_API_KEY` / `BINANCE_API_SECRET` / `GOOGLE_API_KEY`
 （舊的 `gemini_api_key` 仍接受）。
- 🟡 **日誌與交易紀錄被 commit**：`logs/`、`*.log`、`order_record.json`
  都不該進 repo，已列入 `.gitignore`，改放 `data/`。

### 兩個 repo 的關係

- `ai_trade`：舊 CLI 版（`main.py` + APScheduler，`prompt.py` / `prompt_v2.py` /
  `prompt_v3.py`），2025-04-07 commit 訊息寫著 "Last version"。
- `ai_trade_GUI_advance`（本 repo）：GUI 演進版，同日稍早的 "first version"，
  主進入點是 `trading_ui_tk.py`（Tkinter）。本次重構以這個 repo 為主，
  CLI 版不動。

## 交易安全開關

| 變數 | 預設 | 說明 |
| --- | --- | --- |
| `BINANCE_TESTNET` | `true` | 走 Binance 期貨 testnet，不碰真錢 |
| `DRY_RUN` | `true` | 只模擬下單，不呼叫下單 API |
| `TRADING_ENABLED` | `false` | 關閉時策略只分析、不下單 |
| `LIVE_TRADING_CONFIRMED` | `false` | 實盤最後一道確認 |

要送出真實訂單，必須**同時**滿足：
`TRADING_ENABLED=true` + `DRY_RUN=false` +（testnet 或 `LIVE_TRADING_CONFIRMED=true`），
否則啟動時直接拒絕。

即使開啟交易，引擎還會檢查：
- 單筆名目不超過 `MAX_NOTIONAL_USDT`（預設 100 USDT）；
- 槓桿不超過 `MAX_LEVERAGE`（預設 20x）；
- 止損 / 止盈價偏離現價不超過 30%（擋 AI 幻覺價格）；
- 數量大於 0 且不小於交易所最小下單量。

每一筆（包含被擋下、模擬、實盤）都寫入 `data/order_record.json`。

## 設定（`.env`）

見 `.env.example`。重點變數：

```
BINANCE_API_KEY=          # 交易用；只看行情可不填
BINANCE_API_SECRET=
BINANCE_TESTNET=true
GOOGLE_API_KEY=           # AI 分析用
TRADING_ENABLED=false
DRY_RUN=true
DEFAULT_SYMBOL=ETHUSDT
DEFAULT_LEVERAGE=10
MAX_LEVERAGE=20
MAX_NOTIONAL_USDT=100
STRATEGY_INTERVAL_SECONDS=120
LINE_CHANNEL_ACCESS_TOKEN=   # 選填
LINE_TARGET_ID=              # 選填
```

## 測試

```bash
pip install -r requirements-dev.txt
python -m pytest -v
```

測試全部離線（合成 K 線 + 假 Binance 客戶端 + 假 HTTP），
不需要金鑰、不連 Binance、不連 Gemini。涵蓋：
指標公式、AI 回覆驗證（超範圍百分比、缺欄位、未知動作都必須被拒絕）、
設定安全預設、交易引擎四道關卡、下單紀錄原子寫入、LINE 通知。

## 還沒做的事

- PyQt6 介面（`legacy/trading_ui_pyqt6.py`）尚未移植到新架構，
  目前主進入點只有 Tkinter 版。
- 沒有回測功能：策略表現只能看 `data/order_record.json` 的實盤／模擬紀錄。
- 沒有自動處理 Binance testnet 與實盤的帳戶差異（例如 testnet 需另外申請 testnet API key）。
- `prompt_template.txt` 的預設文字仍寫「20 倍槓桿」——那是提示詞文字，
  實際槓桿以 `MAX_LEVERAGE` 與引擎檢查為準，建議同步改成你真正想用的倍數。
- 舊 `order_record.json`（2025-02-09 的 ETH 交易紀錄）已移出 repo；
  如需保留歷史，請從舊 commit 自行取出。

## 風險提醒

期貨合約交易有高風險，槓桿會放大虧損，AI 建議可能錯誤。
本專案不提供投資建議、不保證獲利；實盤前請先在 testnet 與模擬模式
跑過至少一輪完整流程，並確認你能接受最大虧損。
```

