"""写卡里不依赖模型的部分：门槛、按用车场景拆卡、上限、价格段、车型名规则、把模型输出整理成卡（PLAN §6.4–§6.7、§7.2）。"""

from datetime import date

from app.stages.cards import (
    Candidate, Exp, Node, _assemble, _prompt_evidence, _verify_payload, _warning, apply_cap, build_cards, card_polarity,
    card_prompt, market_of, order_for_numbering, owner_threshold, vehicle_names_in, vehicle_rule,
)
from app.taxonomy import GENERAL_MAIN_SCENE, build_vocab

GENERAL = GENERAL_MAIN_SCENE        # 补能、停车这类特殊情形（有依据）
TRIP = "家庭 - 中长途出游"
COMMUTE = "工作 - 工作代步"
_ids = iter(range(1, 100000))


def exp(theme="停车", scene=TRIP, polarity="不满", aspect="窄车位下车难", owner=None, series="问界M9",
        roles=("体验",), price="49.98万", point="", basis=True, purpose=None):
    """scene 是用车场景；None 表示车主没说明场景。有场景的默认带一条原文依据（情境节点）。"""
    eid = next(_ids)
    e = Exp(eid, eid, 1 if series == "问界M9" else 2, series, polarity,
            "正向" if polarity in ("好评", "值得分享") else "负向", theme, scene, aspect, "无",
            owner or f"u{eid}", date(2026, 7, 1), price, point=point, purpose=purpose)
    e.nodes = [Node(next(_ids), role, f"{role}摘要{eid}", f"{role}引文{eid}") for role in roles]
    if scene and basis and not purpose:
        e.nodes.append(Node(next(_ids), "情境", "场景依据", f"依据原句{eid}"))
        e.basis_node = e.nodes[-1].id
    return e


def test_threshold_is_min_owners_or_share_of_owners():
    assert owner_threshold(250, {}) == 3            # 默认 max(3, 1%)
    assert owner_threshold(1999, {}) == 20          # 口碑池大时按 1% 算
    assert owner_threshold(1999, {"card_min_owners": "5", "card_min_owner_pct": "0"}) == 5
    assert owner_threshold(300, {"card_min_owner_pct": "2.5"}) == 8
    assert owner_threshold(10, {"card_min_owners": "abc"}) == 3  # 填错按默认


def test_scene_is_not_a_threshold():
    """车主没说明场景的体验照样出卡，归通用：外观、车机这类话题车主大多不交代场景。"""
    exps = [exp(theme="车机系统", scene=None, point="开机速度") for _ in range(4)]
    cards = build_cards(exps, 3)
    assert len(cards) == 1 and cards[0].scene == GENERAL and cards[0].point == "开机速度"
    assert cards[0].mostly_unstated
    assert cards[0].scene_note() == {"no_scene": 4, "general": 0, "scattered": [], "basis": [], "stated": 0}


def test_below_threshold_points_get_no_card():
    exps = [exp(scene=None, point="窄车位下车") for _ in range(2)] + [exp(scene=None, point="窄车位下车", owner="u-same")] * 2
    assert build_cards(exps, 4) == []  # 4 条体验但只有 3 位车主


def test_scene_cards_by_theme_and_scene():
    """场景卡按"主题 × 方向 × 用车场景"出，不按要点切开，至少 2 位车主；剩下的体验按要点出通用卡（PLAN §6.4 v4.11）。"""
    exps = (
        [exp(point="窄车位下车") for _ in range(2)]                         # 中长途出游：要点 a 2 位
        + [exp(point="开门空间")]                                           # 中长途出游：要点 b 1 位，同一张场景卡
        + [exp(scene=None, point="窄车位下车") for _ in range(3)]           # 没说明场景：要点 a 的通用卡
        + [exp(scene=COMMUTE, point="窄车位下车")]                         # 工作代步只有 1 位：不成场景卡，进通用卡
        + [exp(scene=GENERAL, point="窄车位下车")]                         # 特殊情形：进通用卡
        + [exp(point="全景影像", polarity="好评") for _ in range(2)]        # 方向不同：另一张场景卡
    )
    cards = build_cards(exps, 3)
    summary = sorted((c.kind, c.direction, c.scene, c.point, len(c.owners), c.point_owners) for c in cards)
    assert summary == [
        ("general", "负向", GENERAL, "窄车位下车", 5, 7),     # 要点 a 共 7 位，2 位进了场景卡
        ("scene", "正向", TRIP, "", 2, 2),
        ("scene", "负向", TRIP, "", 3, 3),
    ]
    scene = next(c for c in cards if c.scene_card and c.direction == "负向")
    assert scene.points() == [("窄车位下车", 2), ("开门空间", 1)]
    note = scene.scene_note()
    assert note["points"] == [{"point": "窄车位下车", "owners": 2}, {"point": "开门空间", "owners": 1}]
    assert note["stated"] == 3 and len(note["basis"]) == 3
    general = next(c for c in cards if not c.scene_card)
    note = general.scene_note()
    assert (note["no_scene"], note["general"], note["scattered"]) == (3, 1, [{"main": COMMUTE, "owners": 1}])
    assert "points" not in note and general.mostly_unstated  # 5 位里 3 位没说明场景
    # 每条体验只进一张卡
    ids = [e.id for c in cards for e in c.exps]
    assert len(ids) == len(set(ids)) == len(exps)


def test_scene_threshold_is_a_fixed_number():
    """场景卡门槛是固定人数（默认 2，设置页可调），和通用卡的门槛分开。"""
    exps = [exp(point="p") for _ in range(2)] + [exp(scene=None, point="p")]
    assert [c.kind for c in build_cards(exps, 3)] == ["scene"]            # 2 位够场景卡；剩 1 位不够通用卡
    assert [(c.kind, len(c.owners)) for c in build_cards(exps, 3, scene_threshold=3)] == [("general", 3)]


def test_scattered_point_still_gets_one_card():
    """具体场景都只有 1 位车主：不成场景卡，整个要点合成一张通用卡。"""
    exps = [exp(scene=GENERAL, point="p"), exp(scene=TRIP, point="p"), exp(scene=COMMUTE, point="p")]
    cards = build_cards(exps, 3)
    assert len(cards) == 1 and cards[0].general and len(cards[0].owners) == 3
    note = cards[0].scene_note()
    assert note["no_scene"] == 0 and len(note["scattered"]) == 2 and note["general"] == 1


def test_small_remainder_is_dropped_but_counted():
    exps = [exp(point="p") for _ in range(5)] + [exp(scene=None, point="p")]
    cards = build_cards(exps, 3)
    assert len(cards) == 1 and cards[0].scene_card and cards[0].scene == TRIP and cards[0].point_owners == 5


def test_purpose_basis_is_recorded():
    """按购车用途归的体验：卡上的依据写购车用途（PLAN §6.4 v4.10）。"""
    exps = [exp(scene="家庭 - 家人日常接送", point="p", purpose="接送小孩") for _ in range(3)]
    note = build_cards(exps, 3)[0].scene_note()
    assert note["basis"] == [{"kind": "purpose", "purpose": "接送小孩", "owners": 3}] and note["stated"] == 3


def test_old_studies_without_points_use_aspect():
    exps = [exp(scene=None, aspect="窄车位下车难") for _ in range(3)]
    assert [c.point for c in build_cards(exps, 3)] == ["窄车位下车难"]
    scene = build_cards([exp(aspect="冷热饮随取") for _ in range(2)], 3)[0]
    assert scene.points() == [("冷热饮随取", 2)]


def test_cap_writes_scene_cards_first():
    """超过上限时先写场景卡（本身超过上限就按车主数取），剩下的名额写通用卡（PLAN §6.6 v4.11）。"""
    exps = (
        [exp(scene=None, point="a") for _ in range(9)] + [exp(scene=None, point="b") for _ in range(5)]
        + [exp(point="c") for _ in range(2)] + [exp(theme="冰箱", scene=COMMUTE, polarity="好评", point="d") for _ in range(3)]
    )
    cards = build_cards(exps, 3)
    assert sorted((c.kind, c.point) for c in cards) == [("general", "a"), ("general", "b"), ("scene", ""), ("scene", "")]
    capped = apply_cap(cards, 3)
    assert [c.kind for c in capped] == ["scene", "scene", "general"] and capped[2].point == "a"
    assert [c.theme for c in apply_cap(cards, 1)] == ["冰箱"]  # 场景卡本身超过上限：按车主数取
    assert apply_cap(cards, 10) == cards


def test_numbering_puts_scene_cards_first():
    exps = (
        [exp(scene=None, point="a") for _ in range(3)] + [exp(scene=None, point="b") for _ in range(6)]
        + [exp(theme="冰箱", polarity="好评", point="c") for _ in range(3)]
        + [exp(theme="冰箱", scene=COMMUTE, polarity="好评", point="c") for _ in range(2)]
    )
    cards = order_for_numbering(build_cards(exps, 3), {"停车": 9, "冰箱": 20})
    # 场景卡按工作 → 家庭 → 个人排在前面，通用卡按主题、要点车主数排在后面
    assert [(c.kind, c.scene, c.point) for c in cards] == [
        ("scene", COMMUTE, ""), ("scene", TRIP, ""), ("general", GENERAL, "b"), ("general", GENERAL, "a"),
    ]


def test_market_bands():
    assert market_of(["49.98万", "52.8万", "46万"]) == "高端（30-50万）,豪华（50万+）"
    assert market_of([None, "面议"]) == "全市场（通用）"
    assert market_of(["21.68万"] * 9 + ["60万"]) == "中高端（20-30万）"  # 只占 10% 的档不列


def test_polarity():
    shared = Candidate("车载冰箱", "a", "正向", TRIP, [exp(polarity="值得分享"), exp(polarity="好评")])
    assert card_polarity(shared) == "值得分享"
    assert card_polarity(Candidate("停车", "a", "负向", TRIP, [exp(polarity="不及预期"), exp()] + [exp()])) == "不满"


def test_card_prompt_has_needs_not_kano():
    """写卡不再填用户价值 KANO；价值主题按"车主想要什么"选，可以填"其他"（PLAN §6.7 v4.10）；场景卡有自己的写法（v4.11）。"""
    prompt = card_prompt(build_vocab())
    assert "userValue" not in prompt and "魅力" not in prompt
    assert "便利效率：省时省力" in prompt and "其他：以上都不合适时" in prompt
    assert "场景卡给 points" in prompt and "长途出游时的车内空间" in prompt


def test_vehicle_rule_and_names():
    single = Candidate("停车", "a", "负向", GENERAL, [exp(series="问界M9") for _ in range(8)] + [exp(series="蔚来ES8")])
    allowed, _ = vehicle_rule(single)
    assert allowed == "问界M9"
    mixed = Candidate("停车", "a", "负向", GENERAL, [exp(series="问界M9"), exp(series="蔚来ES8")])
    assert vehicle_rule(mixed)[0] is None
    names = ["问界M9", "蔚来ES8", "问界", "蔚来", "宝马", "理想L"]
    assert vehicle_names_in("我的问界M9停车很难", names, "问界M9") == []
    assert vehicle_names_in("以前开宝马7系，现在问界M9", names, None) == sorted(["问界", "问界M9", "宝马"])
    assert vehicle_names_in("效果不太理想", names, None) == []  # "理想"是常用词，只按"理想L"这类写法查


def test_assemble_groups_reasons_and_remaps_refs():
    vocab = build_vocab()
    owners = ["甲", "乙", "丙"]
    exps = [exp(scene=GENERAL, roles=("情境", "体验", "原因"), owner=o, basis=False) for o in owners]
    c = Candidate("停车", "窄车位下车难", "负向", GENERAL, exps)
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
        "valueTheme": "安全安心", "userValue": "必备 - 中需求",  # 模型多给的 KANO 不要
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
    assert (d.fields["mainScene"], d.fields["subScene"], d.fields["stage"]) == (GENERAL, "", "")
    assert d.fields["valueTheme"] == "安全安心" and d.fields["userValue"] == ""
    assert d.category == "概念 - 全场景安全"
    assert d.issues == []


def test_assemble_reports_problems():
    vocab = build_vocab()
    exps = [exp(roles=("体验",)) for _ in range(2)] + [exp(roles=("体验",), series="蔚来ES8")]
    c = Candidate("停车", "a", "负向", TRIP, exps)
    data = {
        "title": "问界M9 停车太难了，窄车位下车也难，真的非常非常难",
        "paragraphs": [{"text": "只有一段", "refs": []}],
        "mainRole": "老板", "mainSeat": "主驾", "otherRoles": "无", "otherSeats": "无",
        "valueTheme": "安全安心,便利效率", "type": "产品", "productSubcategory": "不存在",
    }
    d = _assemble(c, data, {}, vocab, ["问界M9", "蔚来ES8", "问界"])
    text = "；".join(d.issues)
    for expected in ("主要角色「老板」", "现有产品", "标题超过", "2–3 段", "车型或品牌名", "价值主题只能填一个"):
        assert expected in text
    # 填了两个价值主题：记为"其他"并在问题里写明
    assert d.fields["valueTheme"] == "其他" and "记为「其他」" in text


def test_value_theme_other_is_allowed():
    vocab = build_vocab()
    c = Candidate("外观", "a", "正向", GENERAL, [exp(scene=None, roles=("体验",)) for _ in range(3)])
    data = {"title": "t", "paragraphs": [{"text": "a", "refs": ["exp"]}, {"text": "b", "refs": []}],
            "mainRole": "车主 - 通用", "mainSeat": "主驾", "otherRoles": "无", "otherSeats": "无",
            "valueTheme": "其他", "type": "概念", "productSubcategory": "x", "conceptCategory": "概念 - 全场景安全"}
    d = _assemble(c, data, {}, vocab, [])
    assert d.fields["valueTheme"] == "其他" and not any("价值主题" in i for i in d.issues)
    d = _assemble(c, {**data, "valueTheme": "炫酷"}, {}, vocab, [])
    assert d.fields["valueTheme"] == "其他" and any("价值主题「炫酷」不在场景库词表里，记为「其他」" in i for i in d.issues)


def test_assemble_general_card():
    """车主没说明场景的要点出通用卡：用车场景填"通用 / 特殊场景"，定位按场景库写法，子场景和阶段留空。"""
    vocab = build_vocab()
    exps = [exp(theme="车机系统", scene=None, roles=("体验", "原因"), point="开机速度") for _ in range(3)]
    c = Candidate("车机系统", "开机速度", "负向", GENERAL, exps)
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
    assert (d.fields["positioning"], d.fields["mainScene"], d.fields["subScene"], d.fields["stage"]) == (
        "个人,家庭,工作", GENERAL, "", "")
    assert not any("场景" in i or "定位" in i for i in d.issues)


def test_warning_explains_cap_and_empty_result():
    exps = [exp() for _ in range(3)]
    assert "没有哪个要点达到出卡门槛（通用卡 20 位车主、场景卡 2 位）" in _warning(20, 2, 0, 0, 0, exps)
    assert "场景卡 79 张全部写了" in _warning(3, 2, 79, 335, 300, exps)       # 通用卡按主题轮流取
    assert "通用卡一张没写" in _warning(20, 2, 320, 100, 300, exps)            # 场景卡本身超过上限
    assert _warning(20, 2, 20, 100, 120, exps) is None


def test_verify_sees_the_quotes_the_writer_saw():
    """卡大时写卡只看车主最多的 40 条体验；校验必须看同样的原文，否则会把有依据的事实报成"找不到"。"""
    vocab = build_vocab()
    exps = [exp(scene=None, roles=("体验",), point="p") for _ in range(60)]
    exps[-1].nodes.append(Node(next(_ids), "原因", "原因摘要", "这条原因只有最后一位车主说了"))
    c = Candidate("停车", "p", "负向", GENERAL, exps)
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
