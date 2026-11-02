"""汽车之家详情页分段解析（解析器离线样本，PLAN §13 tests）。

样本按 2026-10-21 实测页面的结构做成，文字是虚构的。覆盖实测踩过的坑：
页面顶部"QQ 空间"分享按钮不能当成"空间"段；标签内空白不规整（`<div  class="kb-conplus">`）；
追加口碑要单独成段，不能并进前一段；页面后面的推荐内容不能算进最后一条追加。
"""

from pathlib import Path

from app.sources.autohome import parse_sections

HTML = (Path(__file__).parent / "fixtures" / "autohome_detail_sample.html").read_text(encoding="utf-8")


def test_sections_in_page_order_with_scores():
    sections = parse_sections(HTML)
    assert [(s["name"], s["score"]) for s in sections] == [
        ("最满意", None), ("最不满意", None), ("空间", 3), ("性价比", 4), ("追加口碑", None), ("追加口碑", None),
    ]


def test_share_button_is_not_a_section():
    sections = parse_sections(HTML)
    assert sum(1 for s in sections if s["name"] == "空间") == 1
    assert next(s for s in sections if s["name"] == "空间")["body"].startswith("后排空间比较小")


def test_body_keeps_line_breaks_entities_and_emoji():
    first = parse_sections(HTML)[0]
    assert first["body"] == "最满意 非常实用&省心\n1.后备箱空间大，可以多放几个行李箱。\n2.冰箱真是带娃神器👍🏻夏天冰镇可乐。"


def test_appends_are_separate_sections_with_notes():
    appends = [s for s in parse_sections(HTML) if s["name"] == "追加口碑"]
    assert [a["note"] for a in appends] == ["购车4个月后追加口碑 | 2025-11-05", "购车1年2个月后追加口碑 | 2026-08-29"]
    assert appends[0]["body"] == "7⃣低速辅助摄像头位置设计得很好。"
    assert "推荐内容" not in appends[1]["body"]


def test_no_sections_on_unknown_page():
    assert parse_sections("<html><body><p>验证页面</p></body></html>") == []
