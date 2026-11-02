"""引文定位与 UTF-16 换算（PLAN §7.1）：含 emoji 的样例必须逐字一致。

tests/fixtures/highlight_cases.json 同时给前端测试用：这里校验后端算出的 UTF-16 位置，
前端校验按这些位置切出来的高亮片段与引文逐字一致。
"""

import json
from pathlib import Path

import pytest

from app.stages.quotes import QuoteLocator, Utf16Index, fold, snippet, to_utf16

CASES = json.loads((Path(__file__).parent / "fixtures" / "highlight_cases.json").read_text(encoding="utf-8"))


def js_slice(text: str, start: int, end: int) -> str:
    """模拟浏览器里 String.prototype.slice：按 UTF-16 单位切。"""
    return text.encode("utf-16-le")[2 * start: 2 * end].decode("utf-16-le")


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_backend_positions_match_fixture(case):
    text = case["text"]
    locator = QuoteLocator([text])
    idx = Utf16Index(text)
    for q in case["quotes"]:
        found = locator.locate(q["quote"])
        assert found is not None
        assert text[found.start: found.end] == q["quote"]
        assert (idx(found.start), idx(found.end)) == (q["start"], q["end"])
        assert js_slice(text, q["start"], q["end"]) == q["quote"]


def test_emoji_cases_really_shift_positions():
    shifted = [c for c in CASES if any(ord(ch) > 0xFFFF for ch in c["text"])]
    assert len(shifted) >= 4  # 至少几条样例的 Python 下标和 UTF-16 下标确实不同
    text = "😂😂停车太难了，车身太宽"
    assert text.find("车身太宽") == 8
    assert to_utf16(text, 8) == 10


def test_locate_prefers_hinted_section():
    locator = QuoteLocator(["空间很大", "后排空间很大"])
    assert locator.locate("空间很大", hint=1).section_pos == 1
    assert locator.locate("空间很大").section_pos == 0


def test_locate_tolerates_whitespace_and_width_but_stores_original():
    body = "油耗 B 是13，我觉得有点偏高，不过能接受。"
    locator = QuoteLocator([body])
    found = locator.locate("油耗B是13,我觉得有点偏高")  # 模型去掉了空格、把全角逗号写成半角
    assert found is not None
    assert body[found.start: found.end] == "油耗 B 是13，我觉得有点偏高"


def test_locate_tolerates_curly_quotes():
    body = "朋友坐了都说“这车真舒服”。"
    found = QuoteLocator([body]).locate('都说"这车真舒服"')
    assert body[found.start: found.end] == "都说“这车真舒服”"


def test_locate_rejects_too_short_or_missing():
    locator = QuoteLocator(["车很好开"])
    assert locator.locate("好") is None
    assert locator.locate("   ") is None
    assert locator.locate("完全不存在的句子") is None


def test_fold_index_maps_back():
    folded, index = fold("Ａ  Ｂ，c")
    assert folded == "ab,c"
    assert index == [0, 3, 4, 5]


def test_snippet_marks_are_utf16_and_relative():
    body = "前面一大段铺垫" * 10 + "😂车身太宽，两边只剩十几公分。" + "后面还有很多内容" * 10
    start = body.find("车身太宽")
    snip = snippet(body, [(start, start + 4, "r1")])
    assert snip["lead"] and snip["tail"]
    mark = snip["marks"][0]
    assert js_slice(snip["text"], mark["start"], mark["end"]) == "车身太宽"
    assert mark["key"] == "r1"


def test_snippet_without_hits():
    snip = snippet("短文本", [])
    assert snip == {"text": "短文本", "lead": False, "tail": False, "marks": []}
