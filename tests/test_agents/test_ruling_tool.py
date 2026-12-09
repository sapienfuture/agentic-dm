"""`make_ruling`: the DM marks a call it made up, so the screen can mark it invented.

The tool only records; the reply's `rulings` come from its calls, never from the prose.
"""

import json

from backend.agents import ruling_tool
from backend.model.text import ToolCall


def _call(arguments, result=None):
    tool = ruling_tool.ruling_tool()
    out = tool.handler(arguments) if result is None else result
    return ToolCall(name=ruling_tool.NAME, arguments=arguments, result=out)


def test_a_ruling_is_recorded_with_its_reason():
    call = _call({"ruling": "Leaping the gap is a hard check (DC 20).",
                  "reason": "no rule covers jumping a chasm"})
    assert ruling_tool.rulings_made([call]) == [{
        "ruling": "Leaping the gap is a hard check (DC 20).",
        "reason": "no rule covers jumping a chasm"}]


def test_an_empty_ruling_is_refused_and_not_recorded():
    call = _call({"ruling": "   ", "reason": "x"})
    assert "error" in json.loads(call.result)
    assert ruling_tool.rulings_made([call]) == []


def test_other_tools_are_not_rulings():
    other = ToolCall(name="roll", arguments={}, result='{"total": 3}')
    assert ruling_tool.rulings_made([other]) == []
