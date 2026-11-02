"""与场景库的关系判定（PLAN §6.8）、覆盖提示（§6.3）、昵称脱敏（§7.7）。"""

from collections import Counter

from app.api.common import mask_nickname, short_label
from app.stages.coverage import coverage
from app.stages.relate import classify

LIBRARY = [
    {"id": "68", "title": "停进狭小的车位", "mainScene": "通用 / 特殊场景", "subScene": "复杂停车环境",
     "stage": "在车内 - 行驶中", "story": "[停进狭小的车位]\n\n老小区车位很窄，车身又大，要来回揉好几把才能停进去。",
     "pain": "窄车位停车要揉好几把", "insight": "大车在窄车位停车需要辅助", "productSubcategory": "泊车安全"},
    {"id": "192", "title": "下车时提醒开门空间", "mainScene": "通用 / 特殊场景", "subScene": "复杂停车环境",
     "stage": "在车内 - 准备下车", "story": "[下车时提醒开门空间]\n\n停好车开门前不知道旁边有没有空间。",
     "pain": "开门前不知道空间", "insight": "下车前需要知道开门空间", "productSubcategory": "停车开门预警"},
]


def card(**over):
    c = {"title": "", "story": "", "pain": "", "insight": "", "mainScene": "通用 / 特殊场景",
         "subScene": "复杂停车环境", "stage": "在车内 - 行驶中", "productSubcategory": ""}
    c.update(over)
    return c


def test_highly_similar_card_in_same_unit_is_evidence():
    relation, refs = classify(card(
        title="老小区窄车位，大车要揉好几把", story="[老小区窄车位，大车要揉好几把]\n\n老小区车位很窄，车身又大，要来回揉好几把才能停进去。",
        pain="窄车位停车要揉好几把", insight="大车在窄车位停车需要辅助"), LIBRARY)
    assert relation == "补证据" and refs[0]["id"] == "68"


def test_same_unit_different_focus_is_related():
    relation, refs = classify(card(title="全景影像看得清", pain="影像清晰", insight="大车停车靠影像"), LIBRARY)
    assert relation == "有相关" and refs[0]["id"] == "68"


def test_same_topic_other_unit_is_related():
    relation, refs = classify(card(stage="在车内 - 短时驻车", title="临停时提醒开门",
                                   productSubcategory="停车开门预警"), LIBRARY)
    assert relation == "有相关" and [r["id"] for r in refs] == ["192"]


def test_unrelated_is_new():
    assert classify(card(mainScene="家庭 - 中长途出游", subScene="大家庭满员出行", title="冷饮与温水"), LIBRARY) == ("新卡", [])


def test_coverage_warnings():
    cards = [{"direction": "正向", "value_theme": "身份地位", "domain": "家庭", "stage": "在车内 - 行驶中"}] * 9 + [
        {"direction": "负向", "value_theme": "便利效率", "domain": "工作", "stage": "在车内 - 行驶中"}]
    cov = coverage(cards, Counter({"最满意": 5, "智能化": 2}))
    text = "；".join(cov["warnings"])
    assert "身份地位、品质品味、社交价值" in text and "「家庭」定位" in text and "负向卡只占 10%" in text
    assert cov["section"][0] == {"name": "最满意", "count": 5}
    assert coverage([], None)["warnings"] == []


def test_mask_nickname():
    assert mask_nickname("千纸鹤飞飞0") == "千纸***0"
    assert mask_nickname("fg小文") == "f***文"
    assert mask_nickname("阿杰") == "阿*"
    assert mask_nickname(None) == "匿名车主"
    assert short_label(5) == "R2S-05" and short_label(120) == "R2S-120"
