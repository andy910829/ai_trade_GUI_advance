# legacy — 未移植的舊版 PyQt6 介面

`trading_ui_pyqt6.py` 是舊版 `trading_ui.py` 原封不動搬過來的備份。

保留原因：它是另一個 UI 實作（PyQt6），Andy 以後可能想繼續用。

目前狀態：**不能直接跑**。它 import 這個 repo 從來沒有的 `prompt_v3`
（`from prompt_v3 import Prompt`，`prompt_v3.py` 只存在於舊 CLI 版
`ai_trade` repo），且使用舊版平鋪模組（`binance_api`、`gemini_api`），
那些檔案在本次重構已被 `aitrade` 套件取代。

要移植的話，需要把它改成 import `aitrade` 套件、並改用
`PromptTemplate`（`aitrade/prompts.py`）取代 `Prompt`；
在完成前，請用根目錄的 `trading_ui_tk.py`（Tkinter 版）當主進入點。
