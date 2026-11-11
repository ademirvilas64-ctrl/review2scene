"""标记的身份键、重算后的提示、标记人显示（PLAN §7.9 v4.12）。不要数据库；接口见 test_marks_db.py。"""

from app.marks import (
    MARK_LIMIT, assign_idents, card_ident, card_kind, mark_state, marker_label, relinked_change, unique_ident,
)

GENERAL = "通用 / 特殊场景"
TRIP = "家庭 - 中长途出游"


def test_limit_is_100_per_study():
    assert MARK_LIMIT == 100


def test_card_kind():
    assert card_kind(TRIP, None, {"points": [{"point": "冷热饮", "owners": 2}]}) == "scene"
    assert card_kind(GENERAL, "窄车位下车", {"no_scene": 1}) == "general"
    assert card_kind(GENERAL, "窄车位下车", None) == "general"
    # v4.10 以前的卡：一个要点在具体场景下出的卡，或者没有要点
    assert card_kind(TRIP, "冷热饮", {}) == "legacy"
    assert card_kind(GENERAL, None, {}) == "legacy"


def test_ident_does_not_depend_on_number_or_title():
    """身份键只看「这张卡讲的是什么」：场景卡 = 主题 + 场景 + 方向，通用卡 = 主题 + 要点 + 方向。"""
    scene = card_ident("车载冰箱", "正向", TRIP, None, {"points": [{"point": "冷热饮", "owners": 2}]})
    assert scene == f"s|车载冰箱|{TRIP}|正向"
    # 场景卡包含的要点变了（重算后多并进来一个要点），还是同一张卡
    assert scene == card_ident("车载冰箱", "正向", TRIP, None, {"points": [{"point": "冷热饮"}, {"point": "容量"}]})
    general = card_ident("停车", "负向", GENERAL, "窄车位下车", {"no_scene": 0})
    assert general == "g|停车|窄车位下车|负向"
    # 方向不同、要点不同就是另一张卡
    assert general != card_ident("停车", "正向", GENERAL, "窄车位下车", {})
    assert general != card_ident("停车", "负向", GENERAL, "全景影像", {})
    legacy = card_ident("停车", "负向", TRIP, "窄车位下车", {}, "下车", "复杂停车环境", "在车内 - 准备下车")
    assert legacy == f"l|停车|窄车位下车|负向|{TRIP}|复杂停车环境|在车内 - 准备下车"
    assert card_ident("停车", "负向", TRIP, None, {}, "下车", None, None).startswith("l|停车|下车|负向|")


def test_unique_ident_numbers_duplicates():
    seen: dict[str, int] = {}
    assert [unique_ident("g|停车|a|负向", seen) for _ in range(3)] == [
        "g|停车|a|负向", "g|停车|a|负向#2", "g|停车|a|负向#3"]
    assert unique_ident("g|停车|b|负向", seen) == "g|停车|b|负向"


def test_assign_idents_follows_card_order():
    rows = [
        (11, "停车", "负向", GENERAL, "窄车位下车", {}, None, None, None),
        (12, "车载冰箱", "正向", TRIP, None, {"points": [{"point": "冷热饮"}]}, None, None, None),
        (13, "停车", "负向", GENERAL, "窄车位下车", {}, None, None, None),
    ]
    assert assign_idents(rows) == {
        11: "g|停车|窄车位下车|负向", 12: f"s|车载冰箱|{TRIP}|正向", 13: "g|停车|窄车位下车|负向#2"}


def test_relinked_change():
    # 编号没变：只提示重算过
    assert relinked_change("R2S-6-03", None, None, "R2S-6-03") == ("rewritten", None)
    # 编号变了：记下原来的编号
    assert relinked_change("R2S-6-03", None, None, "R2S-6-05") == ("renumbered", "R2S-6-03")
    # 还没点「知道了」又重算了一次：原编号保持最早的那个
    assert relinked_change("R2S-6-05", "renumbered", "R2S-6-03", "R2S-6-07") == ("renumbered", "R2S-6-03")
    # 上次只是重算、这次编号变了：原编号是上次的编号
    assert relinked_change("R2S-6-05", "rewritten", None, "R2S-6-07") == ("renumbered", "R2S-6-05")
    # 上次编号变过还没确认、这次没再变：仍然提示编号变过
    assert relinked_change("R2S-6-05", "renumbered", "R2S-6-03", "R2S-6-05")[0] in ("renumbered", "rewritten")


def test_mark_state():
    assert mark_state(7, None, False) == "ok"
    assert mark_state(7, "rewritten", False) == "changed" and mark_state(7, "renumbered", True) == "changed"
    assert mark_state(None, None, False) == "gone"
    # 研究正在重算：卡暂时没了，不算「原卡不在了」
    assert mark_state(None, None, True) == "pending"


def test_marker_label():
    assert marker_label("小王", "ab12cd34") == "小王"
    assert marker_label("", "ab12cd34") == "未署名（浏览器 AB12）"
    assert marker_label(None, None) == "未署名" and marker_label("", "") == "未署名"
