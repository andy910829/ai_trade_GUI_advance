"""AI 回覆解析與驗證（pydantic 模型）。

舊版用 ``json.loads`` 後直接取欄位：缺欄位、型別錯誤、百分比超過 1、
止損價是字串等情況都要到執行期才爆炸（或更糟：靜默用錯的數值下單）。
新版先用 pydantic 驗證結構與範圍，不通過就視為「無法執行」，
引擎直接跳過、不下單。

AI 回覆合約（與舊版相同）：
- ``OPEN_POSITION``：``side`` BUY/SELL、``quantity_percent`` (0, 1]、
  ``stop_loss`` / ``take_profit`` 可為 null。
- ``MODIFY_SL_TP``：``stop_loss`` / ``take_profit`` 至少一個有值。
- ``CLOSE_POSITION``：``close_percent`` (0, 1]。
- ``WAIT``：觀望，不執行任何操作。
"""

from __future__ import annotations

import json
import re
from enum import StrEnum
from typing import Literal

from loguru import logger
from pydantic import BaseModel, Field, model_validator


class Action(StrEnum):
    OPEN_POSITION = "OPEN_POSITION"
    MODIFY_SL_TP = "MODIFY_SL_TP"
    CLOSE_POSITION = "CLOSE_POSITION"
    WAIT = "WAIT"


class _BaseAction(BaseModel):
    action: Action
    reason: str = ""

    model_config = {"extra": "ignore"}


class OpenPositionAction(_BaseAction):
    action: Literal[Action.OPEN_POSITION] = Action.OPEN_POSITION
    side: Literal["BUY", "SELL"]
    quantity_percent: float = Field(gt=0, le=1)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)


class ModifySlTpAction(_BaseAction):
    action: Literal[Action.MODIFY_SL_TP] = Action.MODIFY_SL_TP
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _at_least_one(self) -> ModifySlTpAction:
        if self.stop_loss is None and self.take_profit is None:
            raise ValueError("MODIFY_SL_TP 至少要提供 stop_loss 或 take_profit 其中一個")
        return self


class ClosePositionAction(_BaseAction):
    action: Literal[Action.CLOSE_POSITION] = Action.CLOSE_POSITION
    close_percent: float = Field(default=1.0, gt=0, le=1)


class WaitAction(_BaseAction):
    action: Literal[Action.WAIT] = Action.WAIT


AIAction = OpenPositionAction | ModifySlTpAction | ClosePositionAction | WaitAction


def _extract_json_object(text: str) -> str:
    """從回覆中取出 JSON 物件：優先 ```json 區塊，否則取第一個 {...}。"""
    fenced = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1).strip().lstrip("\ufeff")
    brace = re.search(r"\{.*\}", text, re.DOTALL)
    if brace:
        return brace.group(0).strip().lstrip("\ufeff")
    raise ValueError("回覆中找不到 JSON 物件")


def parse_response(response_text: str | None) -> AIAction | None:
    """解析並驗證 AI 回覆；空回覆 / 解析失敗 / 驗證失敗都回傳 None。

    呼叫端（引擎）收到 None 時視為「本次不動作」，絕對不要重試下單。
    """
    if not response_text or not response_text.strip():
        logger.error("收到的 AI 回應為空")
        return None
    try:
        raw = json.loads(_extract_json_object(response_text))
    except (ValueError, json.JSONDecodeError) as e:
        logger.error(f"解析 AI 回應 JSON 失敗：{e}；原始回覆前 500 字：{response_text[:500]!r}")
        return None
    if not isinstance(raw, dict):
        logger.error(f"AI 回應不是 JSON 物件：{raw!r}")
        return None
    action_name = str(raw.get("action", "")).upper()
    try:
        if action_name == Action.OPEN_POSITION:
            parsed = OpenPositionAction(**raw)
        elif action_name == Action.MODIFY_SL_TP:
            parsed = ModifySlTpAction(**raw)
        elif action_name == Action.CLOSE_POSITION:
            parsed = ClosePositionAction(**raw)
        elif action_name == Action.WAIT:
            parsed = WaitAction(**raw)
        else:
            logger.warning(f"未知的 AI action：{action_name!r}，本次不動作")
            return None
    except Exception as e:
        logger.error(f"AI 回應驗證失敗（{e}），原始資料：{raw}")
        return None
    logger.info(f"成功解析 AI 回應：{parsed.model_dump()}")
    return parsed
