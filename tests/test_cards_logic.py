"""写卡里不依赖模型的部分：门槛、拆卡、上限、价格段、车型名规则、把模型输出整理成卡（PLAN §6.4–§6.7、§7.2）。"""

from datetime import date

from app.stages.cards import (
    Candidate, Exp, Node, _assemble, _prompt_evidence, _verify_payload, _warning, apply_cap, build_cards, card_polarity, market_of, order_for_numbering,
    owner_threshold, user_value_hint, vehicle_names_in, vehicle_rule,
)
from app.taxonomy import build_vocab

PARK = ("通用 / 特殊场景", "复杂停车环境", "在车内 - 准备下车")
TRIP = ("家庭 - 中长途出游", "大家庭满员出行", "在车内 - 行驶中")
COMMUTE = ("工作 - 工作代步", "早晚高峰通勤", "在车内 - 行驶中")
_ids = iter(range(1, 100000))


def exp(theme="停车", scene=PARK, polarity="不满", aspect="窄车位下车难", owner=None, series="问界M9",
        roles=("体验",), price="49.98万", point=""):
    eid = next(_ids)
    e = Exp(eid, eid, 1 if series == "问界M9" else 2, series, polarity,
            "正向" if polarity in ("好评", "值得分享") else "负向", theme, scene, aspect, "无",
            owner or f"u{eid}", date(2026, 7, 1), price, point=point)
    e.nodes = [Node(next(_ids), role, f"{role}摘要{eid}", f"{role}引文{eid}") for role in roles]
    return e


def test_threshold_is_min_owners_or_share_of_owners():
    assert owner_threshold(250, {}) == 3            # 默认 max(3, 1%)
    assert owner_threshold(1999, {}) == 20          # 口碑池大时按 1% 算
    assert owner_threshold(1999, {"card_min_owners": "5", "card_min_owner_pct": "0"}) == 5
    assert owner_threshold(300, {"card_min_owner_pct": "2.5"}) == 8
    assert owner_threshold(10, {"card_min_owners": "abc"}) == 3  # 填错按默认


def test_scene_is_not_a_threshold():
    """车主没说明场景的体验照样出卡：外观、车机这类话题车主大多不交代场景。"""
    exps = [exp(theme="车机系统", scene=None, point="开机速度") for _ in range(4)]
    cards = build_cards(exps, 3)
    assert len(cards) == 1 and cards[0].scene is None and cards[0].point == "开机速度"
    assert cards[0].scene_note() == {"no_scene": 4, "scattered": []}


def test_below_threshold_points_get_no_card():
    exps = [exp(point="窄车位下车") for _ in range(2)] + [exp(point="窄车位下车", owner="u-same")] * 2
    assert build_cards(exps, 4) == []  # 4 条体验但只有 3 位车主


def test_points_split_into_scene_versions():
    exps = (
        [exp(point="窄车位下车") for _ in range(3)]                        # 准备下车：3 位，单独成卡
        + [exp(scene=None, point="窄车位下车") for _ in range(2)]          # 没说明场景
        + [exp(scene=TRIP, point="窄车位下车")]                           # 零散场景：1 位，并进"场景未说明"
        + [exp(point="全景影像", polarity="好评") for _ in range(3)]       # 方向不同、要点不同，另一组
        + [exp(point="自动泊车") for _ in range(2)]                        # 不够门槛
    )
    cards = build_cards(exps, 3)
    summary = sorted((c.point, c.direction, c.scene is None, len(c.owners), c.point_owners) for c in cards)
    assert summary == [
        ("全景影像", "正向", False, 3, 3),
        ("窄车位下车", "负向", False, 3, 6),
        ("窄车位下车", "负向", True, 3, 6),
    ]
    rest = next(c for c in cards if c.scene is None)
    assert rest.scene_note() == {
        "no_scene": 2, "scattered": [{"main": TRIP[0], "sub": TRIP[1], "stage": TRIP[2], "owners": 1}],
    }


def test_scattered_point_still_gets_one_card():
    """要点够门槛、但没有哪个场景够门槛：整个要点合成一张"场景未说明"的卡。"""
    exps = [exp(scene=PARK, point="p"), exp(scene=TRIP, point="p"), exp(scene=COMMUTE, point="p")]
    cards = build_cards(exps, 3)
    assert len(cards) == 1 and cards[0].scene is None and len(cards[0].owners) == 3
    assert cards[0].scene_note()["no_scene"] == 0 and len(cards[0].scene_note()["scattered"]) == 3


def test_small_remainder_is_dropped_but_counted():
    exps = [exp(point="p") for _ in range(5)] + [exp(scene=None, point="p")]
    cards = build_cards(exps, 3)
    assert len(cards) == 1 and cards[0].scene == PARK and cards[0].point_owners == 6


def test_old_studies_without_points_use_aspect():
    exps = [exp(aspect="窄车位下车难") for _ in range(3)]
    assert [c.point for c in build_cards(exps, 3)] == ["窄车位下车难"]


def test_rank_and_cap_keep_one_card_per_point_first():
    exps = (
        [exp(point="a") for _ in range(9)] + [exp(scene=None, point="a") for _ in range(5)]
        + [exp(point="b") for _ in range(3)] + [exp(theme="冰箱", scene=TRIP, polarity="好评", point="c") for _ in range(4)]
    )
    cards = build_cards(exps, 3)
    assert sorted((c.point, c.rank) for c in cards) == [("a", 0), ("a", 1), ("b", 0), ("c", 0)]
    capped = apply_cap(cards, 3)
    assert sorted(c.point for c in capped) == ["a", "b", "c"]  # 先保证每个要点一张
    assert all(c.rank == 0 for c in capped)
    assert apply_cap(cards, 10) == cards


def test_numbering_follows_theme_then_point_owners():
    exps = (
        [exp(point="a") for _ in range(3)] + [exp(point="b") for _ in range(6)]
        + [exp(theme="冰箱", scene=TRIP, polarity="好评", point="c") for _ in range(3)]
    )
    cards = order_for_numbering(build_cards(exps, 3), {"停车": 9, "冰箱": 20})
    assert [c.point for c in cards] == ["c", "b", "a"]


def test_market_bands():
    assert market_of(["49.98万", "52.8万", "46万"]) == "高端（30-50万）,豪华（50万+）"
    assert market_of([None, "面议"]) == "全市场（通用）"
    assert market_of(["21.68万"] * 9 + ["60万"]) == "中高端（20-30万）"  # 只占 10% 的档不列


def test_polarity_and_user_value_hint():
    shared = Candidate("车载冰箱", "a", "正向", TRIP, [exp(polarity="值得分享"), exp(polarity="好评")])
    assert card_polarity(shared) == "值得分享"
    assert user_value_hint(shared) == "魅力 - 中需求"
    many = Candidate("停车", "a", "负向", PARK, [exp() for _ in range(6)])
    assert user_value_hint(many) == "必备 - 高需求"


def test_vehicle_rule_and_names():
    single = Candidate("停车", "a", "负向", PARK, [exp(series="问界M9") for _ in range(8)] + [exp(series="蔚来ES8")])
    allowed, _ = vehicle_rule(single)
    assert allowed == "问界M9"
    mixed = Candidate("停车", "a", "负向", PARK, [exp(series="问界M9"), exp(series="蔚来ES8")])
    assert vehicle_rule(mixed)[0] is None
    names = ["问界M9", "蔚来ES8", "问界", "蔚来", "宝马", "理想L"]
    assert vehicle_names_in("我的问界M9停车很难", names, "问界M9") == []
    assert vehicle_names_in("以前开宝马7系，现在问界M9", names, None) == sorted(["问界", "问界M9", "宝马"])
    assert vehicle_names_in("效果不太理想", names, None) == []  # "理想"是常用词，只按"理想L"这类写法查


def test_assemble_groups_reasons_and_remaps_refs():
    vocab = build_vocab()
    owners = ["甲", "乙", "丙"]
    exps = [exp(roles=("情境", "体验", "原因"), owner=o) for o in owners]
    c = Candidate("停车", "窄车位下车难", "负向", PARK, exps)
    reasons = [n for e in exps for n in e.nodes if n.role == "原因"]
    short = {f"n{i}": n for i, n in enumerate([n for e in exps for n in e.nodes], 1)}
    rid = {n.id: k for k, n in short.items()}
    data = {
        "title": "窄车位停好后，家人下车难",
        "paragraphs": [
            {"text": "带着老人孩子出门，商场车位总是很窄。", "refs": ["ctx"]},
            {"text": "车身太宽，停好后两边只剩十几公分，开门得小心翼翼。", "refs": ["exp", "r1", "r2"]},
            {"text": "希望停车前就能知道停进去好不好下车。", "refs": []},
        ],
        "pain": "窄车位停好后开门空间不够，老人孩子下车容易蹭到邻车",
        "insight": "停车前就要考虑乘员下车空间",
        "featureLogic": "停车时提示两侧开门空间",
        "breakdown": {
            "exp": {"text": "开门受限", "ids": [rid[n.id] for e in exps for n in e.nodes if n.role == "体验"]},
            # 模型给的第 1 组只有 1 位车主，第 2 组有 2 位：整理后按车主数重新编号
            "reasons": [{"text": "标线模糊", "ids": [rid[reasons[0].id]]},
                        {"text": "车身太宽", "ids": [rid[reasons[1].id], rid[reasons[2].id]]}],
        },
        "mainRole": "车主 - 中年家长", "mainSeat": "主驾", "otherRoles": "老人，孩子", "otherSeats": "二排",
        "valueTheme": "安全安心", "userValue": "必备 - 中需求",
        "type": "概念", "productSubcategory": "泊车安全", "conceptCategory": "概念 - 全场景安全",
    }
    d = _assemble(c, data, short, vocab, ["问界M9", "问界"])
    keys = [n["key"] for n in d.nodes]
    assert keys == ["ctx", "exp", "r1", "r2", "ins"]
    r1 = next(n for n in d.nodes if n["key"] == "r1")
    assert r1["text"] == "车身太宽" and len(r1["ids"]) == 2  # 车主多的原因排第一
    assert r1["label"] == "原因①"
    # 模型写的 r1（标线模糊）现在是 r2，r2（车身太宽）现在是 r1
    assert d.paragraphs[1]["refs"] == ["exp", "r2", "r1"]
    assert d.paragraphs[2]["refs"] == []
    assert d.fields["otherRoles"] == "老人,孩子"  # 全角逗号、顿号统一成英文逗号
    assert d.fields["story"].startswith("[窄车位停好后，家人下车难]\n\n带着老人孩子出门")
    assert d.fields["positioning"] == "个人,家庭,工作"
    assert d.category == "概念 - 全场景安全"
    assert d.issues == []


def test_assemble_reports_problems():
    vocab = build_vocab()
    exps = [exp(roles=("体验",)) for _ in range(2)] + [exp(roles=("体验",), series="蔚来ES8")]
    c = Candidate("停车", "a", "负向", PARK, exps)
    data = {
        "title": "问界M9 停车太难了，窄车位下车也难，真的非常非常难",
        "paragraphs": [{"text": "只有一段", "refs": []}],
        "mainRole": "老板", "mainSeat": "主驾", "otherRoles": "无", "otherSeats": "无",
        "valueTheme": "安全安心", "userValue": "必备 - 中需求", "type": "产品", "productSubcategory": "不存在",
    }
    d = _assemble(c, data, {}, vocab, ["问界M9", "蔚来ES8", "问界"])
    text = "；".join(d.issues)
    for expected in ("主要角色「老板」", "现有产品", "标题超过", "2–3 段", "车型或品牌名"):
        assert expected in text


def test_assemble_card_without_scene():
    vocab = build_vocab()
    exps = [exp(theme="车机系统", scene=None, roles=("体验", "原因"), point="开机速度") for _ in range(3)]
    c = Candidate("车机系统", "开机速度", "负向", None, exps)
    data = {
        "title": "车机开机要等好几秒",
        "paragraphs": [{"text": "每次上车车机都要等好几秒才能用。", "refs": ["exp"]},
                       {"text": "希望上车就能用。", "refs": []}],
        "pain": "开机慢", "insight": "上车即用", "featureLogic": "预启动",
        "breakdown": {"exp": {"text": "开机慢", "ids": []}, "reasons": []},
        "mainRole": "车主 - 通用", "mainSeat": "主驾", "otherRoles": "无", "otherSeats": "无",
        "valueTheme": "便利效率", "userValue": "必备 - 中需求",
        "type": "概念", "productSubcategory": "车机预启动", "conceptCategory": "概念 - 全场景安全",
    }
    d = _assemble(c, data, {}, vocab, ["问界M9"])
    assert (d.fields["positioning"], d.fields["mainScene"], d.fields["subScene"], d.fields["stage"]) == ("", "", "", "")
    assert not any("场景" in i or "定位" in i for i in d.issues)


def test_warning_explains_cap_and_empty_result():
    exps = [exp() for _ in range(3)]
    assert "没有哪个要点达到出卡门槛（20 位车主）" in _warning(20, 0, 0, 0, exps)
    assert "其余要点没写卡" in _warning(20, 365, 391, 300, exps)       # 要点比上限还多
    assert "每个要点都写了" in _warning(20, 250, 391, 300, exps)        # 只砍了部分场景版本
    assert _warning(20, 100, 120, 120, exps) is None


def test_verify_sees_the_quotes_the_writer_saw():
    """卡大时写卡只看车主最多的 40 条体验；校验必须看同样的原文，否则会把有依据的事实报成"找不到"。"""
    vocab = build_vocab()
    exps = [exp(scene=None, roles=("体验",), point="p") for _ in range(60)]
    exps[-1].nodes.append(Node(next(_ids), "原因", "原因摘要", "这条原因只有最后一位车主说了"))
    c = Candidate("停车", "p", "负向", None, exps)
    _, short = _prompt_evidence(c)
    shown = {n.id for n in short.values()}
    data = {"title": "t", "paragraphs": [{"text": "a", "refs": ["exp", "r1"]}, {"text": "b", "refs": []}],
            "breakdown": {"exp": {"text": "体验", "ids": []}, "reasons": []}}
    d = _assemble(c, data, short, vocab, [])
    payload = _verify_payload(d, {n.id: n for e in exps for n in e.nodes}, shown)
    shown_quotes = {n.quote for n in short.values() if n.role == "体验"}
    assert set(payload["evidence"]["exp"]["quotes"]) <= shown_quotes
    assert len(payload["evidence"]["exp"]["quotes"]) == 30


def test_cap_takes_points_theme_by_theme():
    """要点比上限多时按主题轮流取，小主题的头几个要点不会被大主题靠后的要点挤掉。"""
    big = [exp(theme="外观", scene=None, polarity="好评", point=f"外观{i}") for i in range(4) for _ in range(9 - i)]
    small = [exp(theme="车机", scene=None, point=f"车机{i}") for i in range(2) for _ in range(3)]
    cards = build_cards(big + small, 3)
    assert len(cards) == 6
    picked = apply_cap(cards, 4)
    assert sorted(c.point for c in picked) == ["外观0", "外观1", "车机0", "车机1"]
