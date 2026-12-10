"""AI 回覆解析測試：合法回覆要通過、不合法要被擋下（不下單）。"""

from __future__ import annotations

from aitrade.ai_response import (
    Action,
    ClosePositionAction,
    ModifySlTpAction,
    OpenPositionAction,
    WaitAction,
    parse_response,
)


def test_parse_open_position_json_block():
    text = """```json
{"action": "OPEN_POSITION", "side": "BUY", "quantity_percent": 0.5,
 "stop_loss": 2900, "take_profit": 3200, "reason": "突破"}
```"""
    parsed = parse_response(text)
    assert isinstance(parsed, OpenPositionAction)
    assert parsed.side == "BUY"
    assert parsed.quantity_percent == 0.5
    assert parsed.stop_loss == 2900


def test_parse_bare_json():
    parsed = parse_response('{"action": "WAIT", "reason": "盤整"}')
    assert isinstance(parsed, WaitAction)
    assert parsed.action == Action.WAIT


def test_parse_modify_and_close():
    parsed = parse_response('{"action": "MODIFY_SL_TP", "stop_loss": 2950, "take_profit": null, "reason": "移動止損"}')
    assert isinstance(parsed, ModifySlTpAction)
    assert parsed.stop_loss == 2950
    parsed = parse_response('{"action": "CLOSE_POSITION", "close_percent": 1, "reason": "止盈"}')
    assert isinstance(parsed, ClosePositionAction)
    assert parsed.close_percent == 1.0


def test_reject_quantity_percent_over_one():
    # 舊版會直接採用這個數字下單；新版必須拒絕
    assert parse_response('{"action": "OPEN_POSITION", "side": "BUY", "quantity_percent": 1.5, "reason": "x"}') is None


def test_reject_missing_side():
    assert parse_response('{"action": "OPEN_POSITION", "quantity_percent": 0.5, "reason": "x"}') is None


def test_reject_modify_without_prices():
    assert parse_response('{"action": "MODIFY_SL_TP", "reason": "x"}') is None


def test_reject_unknown_action():
    assert parse_response('{"action": "DO_SOMETHING_ELSE", "reason": "x"}') is None


def test_reject_garbage_and_empty():
    assert parse_response("這不是 JSON") is None
    assert parse_response("") is None
    assert parse_response(None) is None
