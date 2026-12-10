"""Gemini 呼叫（新版 ``google-genai`` SDK，async）。

舊版問題：
- 用已棄用的 ``google-generativeai==0.3.2``（``import google.generativeai as palm``）。
- 速率限制寫錯：「每日上限 60 次」但程式每 60 秒就重置計數，
  實際上等於每分鐘 60 次；模型用罄時才換備用模型。
- ``gemini_api.py`` 還 import 這個 repo 沒有的 ``prompt_v3``，
  在 GUI 版裡根本無法 import。

新版：``google-genai`` 的 async client、每分鐘請求數上限（預設 15 RPM，
可由 ``GEMINI_MAX_RPM`` 調整）、主模型失敗自動換備用模型。
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import deque

from loguru import logger

from .config import Settings
from .errors import AIServiceError, ConfigError

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError as _exc:  # pragma: no cover
    raise ImportError("缺少 google-genai，請先執行：pip install -r requirements.txt") from _exc


class GeminiClient:
    """Gemini 文字生成客戶端（async、帶速率限制與備用模型）。"""

    def __init__(self, settings: Settings) -> None:
        if not settings.google_api_key:
            raise ConfigError("要使用 AI 分析，必須設定 GOOGLE_API_KEY。")
        self._settings = settings
        self._client = self._build_client()
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()

    def _build_client(self) -> genai.Client:
        # httpx（google-genai 內部使用）解析 NO_PROXY 時遇到帶括號的 IPv6
        # 位址（例如 [::1]）會直接拋 InvalidURL。先把這類項目暫時剔除，
        # 建好 client 後立刻還原環境變數。
        saved: dict[str, str] = {}
        for var in ("NO_PROXY", "no_proxy"):
            value = os.environ.get(var)
            if value and "[" in value:
                saved[var] = value
                os.environ[var] = ",".join(p for p in value.split(",") if not p.strip().startswith("["))
        try:
            return genai.Client(api_key=self._settings.google_api_key)
        finally:
            os.environ.update(saved)

    @property
    def models(self) -> list[str]:
        models = [self._settings.gemini_model]
        for m in self._settings.gemini_fallback_models:
            if m not in models:
                models.append(m)
        return models

    async def _wait_for_rate_limit(self) -> None:
        """每分鐘最多 GEMINI_MAX_RPM 次呼叫；超過就等到最舊的一次滿 60 秒。"""
        async with self._lock:
            now = time.monotonic()
            window = 60.0
            while self._calls and self._calls[0] <= now - window:
                self._calls.popleft()
            if len(self._calls) >= self._settings.gemini_max_rpm:
                sleep_for = window - (now - self._calls[0]) + 0.1
                logger.warning(f"Gemini 速率限制：等待 {sleep_for:.1f} 秒")
                await asyncio.sleep(sleep_for)
                now = time.monotonic()
                while self._calls and self._calls[0] <= now - window:
                    self._calls.popleft()
            self._calls.append(time.monotonic())

    async def ask(self, prompt: str) -> str:
        """送提示詞、回傳文字；主模型失敗時依序試備用模型。"""
        errors: list[str] = []
        for model in self.models:
            try:
                await self._wait_for_rate_limit()
                response = await self._client.aio.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        response_mime_type="application/json",
                    ),
                )
                text = (response.text or "").strip()
                if not text:
                    raise AIServiceError(f"{model} 回傳空內容")
                logger.debug(f"Gemini（{model}）回覆成功，長度 {len(text)} 字元")
                return text
            except AIServiceError:
                raise
            except Exception as e:
                errors.append(f"{model}: {e}")
                logger.warning(f"Gemini 模型 {model} 失敗：{e}，嘗試下一個模型")
        raise AIServiceError("所有 Gemini 模型都無法回應：" + "; ".join(errors))

    async def ask_json(self, prompt: str) -> str:
        """與 ask() 相同，但提示詞已要求 JSON 回覆（由呼叫端解析）。"""
        return await self.ask(prompt)
