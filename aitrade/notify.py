"""LINE 通知（取代舊版 ``push_line_message.py``）。

舊版把 LINE Channel Access Token 與目標 ID 寫死在程式碼裡，
又把檔案 commit 上公開 GitHub——任何人拿到 token 就能用你的
LINE Bot 名義發訊息。**請立即到 LINE Developers 後台撤銷舊 token
重新發一組**（只刪檔案、只改新分支是清不掉 git 歷史紀錄的）。

新版：
- token 與目標 ID 只從環境變數 ``LINE_CHANNEL_ACCESS_TOKEN`` /
  ``LINE_TARGET_ID`` 讀取；沒設定就靜默跳過（回傳 False，不報錯）。
- 用 httpx async 呼叫，不阻塞策略迴圈；失敗只寫 log，不讓通知失敗
  拖垮交易流程；token 絕對不寫進日誌。
"""

from __future__ import annotations

import httpx
from loguru import logger

from .config import Settings

LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"


class LineNotifier:
    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self._token = settings.line_channel_access_token
        self._target = settings.line_target_id
        self._client = client

    @property
    def configured(self) -> bool:
        return bool(self._token and self._target)

    async def push_message(self, text: str) -> bool:
        """推播一則文字訊息；未設定或發送失敗回傳 False，不丟例外。"""
        if not self.configured:
            logger.debug("LINE 未設定（LINE_CHANNEL_ACCESS_TOKEN / LINE_TARGET_ID），跳過通知。")
            return False
        payload = {
            "to": self._target,
            "messages": [{"type": "text", "text": text}],
        }
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        try:
            if self._client is not None:
                response = await self._client.post(LINE_PUSH_URL, headers=headers, json=payload)
            else:
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.post(LINE_PUSH_URL, headers=headers, json=payload)
            if 200 <= response.status_code < 300:
                return True
            logger.warning(f"LINE 推播失敗：HTTP {response.status_code}：{response.text[:200]}")
            return False
        except Exception as e:
            logger.warning(f"LINE 推播失敗（不影響交易流程）：{e}")
            return False
