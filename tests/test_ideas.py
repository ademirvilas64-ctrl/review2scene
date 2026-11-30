"""需求合并、草稿与座舱 idea（PLAN §6.10–§6.11 v4.15）的纯逻辑：放哪个场景、主线车主、分组和评价证据、
编号顺序、草稿 7 栏的组装、话题小结的候选。不调模型、不连库。"""

from __future__ import annotations

from datetime import date

from app.stages.ideas import (
    Group, Node, Voice, assemble, build_groups, consolidated_names, main_voice_rank, order_ideas, place_scene,
    topic_candidates,
)
from app.stages.voices import CLUE, EVALUATION, STORY
from app.taxonomy import GENERAL_MAIN_SCENE, build_vocab

VOCAB = build_vocab()
WORK = "工作 - 休闲商务社交"
FORMAL = "工作 - 正式商务接送"
TRIP = "家庭 - 中长途出游"


def voice(vid: int, owner: str, *, scene: str | None = None, level: str = CLUE, quotes: dict[str, int] | None = None,
          theme: str = "座椅舒适性", point: str = "腰部支撑", posted: date | None = None, review: int | None = None,
          exp: str = "跑长途腰都快断了", direction: str = "负向", series: str = "Panamera") -> Voice:
    nodes = [Node(vid * 10, "体验", exp)]
    for key, nid in (quotes or {}).items():
        nodes.append(Node(nid, {"moment": "情境", "stuck": "影响", "cope": "应对"}[key], f"{key}原话{vid}"))
    return Voice(vid, review or vid, 7, series, "autohome", f"show{vid}", "不满", direction, theme, point, scene, level,
                 f"需求{vid}", owner, posted, "120万", nodes=nodes, quote_nodes=dict(quotes or {}))


def test_place_scene_by_owners_then_scene_order():
    # 具体场景按车主数取最多的；车主数一样按场景顺序（工作 → 家庭 → 个人）
    vs = [voice(1, "a", scene=TRIP), voice(2, "b", scene=WORK), voice(3, "c", scene=WORK), voice(4, "d")]
    assert place_scene(vs) == (WORK, [{"scene": TRIP, "owners": 1}])
    tie = [voice(1, "a", scene=TRIP), voice(2, "b", scene=WORK)]
    assert place_scene(tie)[0] == WORK
    # 同一位车主说了两次只算一位
    same_owner = [voice(1, "a", scene=TRIP), voice(2, "a", scene=TRIP), voice(3, "b", scene=WORK), voice(4, "c", scene=WORK)]
    assert place_scene(same_owner)[0] == WORK
    # 都没交代具体场景（看不出场景、特殊情形）：放通用
    assert place_scene([voice(1, "a"), voice(2, "b", scene=GENERAL_MAIN_SCENE)]) == (GENERAL_MAIN_SCENE, [])


def test_main_voice_prefers_story_then_quotes_then_newest():
    clue_rich = voice(1, "a", level=CLUE, quotes={"moment": 101, "stuck": 102, "cope": 103})
    story_poor = voice(2, "b", level=STORY, quotes={"stuck": 201})
    story_rich = voice(3, "c", level=STORY, quotes={"moment": 301, "stuck": 302})
    story_rich_new = voice(4, "d", level=STORY, quotes={"moment": 401, "stuck": 402}, posted=date(2026, 9, 1))
    ordered = sorted([clue_rich, story_poor, story_rich, story_rich_new], key=main_voice_rank)
    assert [v.id for v in ordered] == [4, 3, 2, 1]


def test_build_groups_merges_by_need_and_attaches_evaluations():
    a = voice(1, "a", level=STORY, quotes={"stuck": 11})
    b = voice(2, "b")
    c = voice(3, "c", theme="后备箱空间", point="后备箱容积", exp="叫代驾要腾后备箱")
    same_point = voice(4, "d", level=EVALUATION, exp="座椅偏硬")
    other_point = voice(5, "e", level=EVALUATION, point="座椅通风", exp="通风很凉快")
    same_review = voice(6, "a", level=EVALUATION, review=1, exp="同一条口碑里的评价")
    names = {1: "长途腰背疲劳需要缓解", 2: "长途腰背疲劳需要缓解", 3: "饭局叫代驾要腾后备箱"}
    groups = {g.name: g for g in build_groups([a, b, c], names, [same_point, other_point, same_review])}
    assert set(groups) == {"长途腰背疲劳需要缓解", "饭局叫代驾要腾后备箱"}
    fatigue = groups["长途腰背疲劳需要缓解"]
    assert fatigue.main.id == 1 and [v.id for v in fatigue.voices] == [1, 2] and fatigue.has_story
    # 同主题、同要点的评价级挂成评价证据；要点不同的不挂；成员自己那条口碑里的评价不重复挂
    assert [e.id for e in fatigue.evals] == [4]
    assert groups["饭局叫代驾要腾后备箱"].evals == [] and not groups["饭局叫代驾要腾后备箱"].has_story


def test_order_ideas_scene_then_story_then_owners():
    g1 = Group("通用的", [voice(1, "a")])
    g2 = Group("工作线索", [voice(2, "b", scene=WORK), voice(3, "c", scene=WORK)])
    g3 = Group("工作故事", [voice(4, "d", scene=WORK, level=STORY)])
    g4 = Group("家庭的", [voice(5, "e", scene=TRIP, level=STORY)])
    assert [g.name for g in order_ideas([g1, g2, g3, g4])] == ["工作故事", "工作线索", "家庭的", "通用的"]


def test_stable_key_survives_rebuild():
    """主线车主那条原声的稳定键只看平台、口碑编号和体验原句：体验重建后 id 变了，键不变（标记、改过的方向靠它）。"""
    a = voice(1, "a", exp="叫代驾要腾后备箱")
    b = voice(99, "a", exp="叫代驾要腾后备箱")
    b.show_id = a.show_id
    assert a.stable_key == b.stable_key
    c = voice(1, "a", exp="别的体验")
    assert c.stable_key != a.stable_key


def test_assemble_draft_quotes_come_from_main_voice():
    main = voice(1, "a", scene=WORK, level=STORY, quotes={"moment": 11, "stuck": 12}, theme="后备箱空间")
    other = voice(2, "b", scene=WORK, theme="后备箱空间", quotes={"cope": 21})
    g = Group("饭局叫代驾要腾后备箱", [main, other])
    data = {
        "title": "饭局后叫代驾，后备箱要当场腾空", "need": "商务饭局后叫代驾，后备箱的东西得当场挪到后座，需要更好地管理车里的物品",
        "solutions": [{"text": "饭局当天提前提醒腾出后备箱"}, {"text": "车内物品分区记录"}, {"text": "代驾模式一键整理"},
                      {"text": "多出来的第四个"}],
        "direction": "座舱空间服务", "who": "做生意的车主，和客户吃完饭", "pain": "要当场挪东西", "expect": "不用当场腾挪",
        "after": "代驾到了直接出发", "story": ["那天饭局结束叫代驾。", "后备箱的东西得挪到后座。", "希望以后不用这样。"],
        "mainRole": "车主 - 小生意人/中层", "mainSeat": "主驾", "otherRoles": "无", "otherSeats": "无",
        "valueTheme": "便利效率", "type": "概念", "productSubcategory": "代驾交接", "conceptCategory": "概念 - 事务随行",
    }
    d = assemble(g, data, VOCAB, ["Panamera", "揽胜"])
    assert d.scene == WORK and d.direction == "座舱空间服务"
    assert [s["text"] for s in d.solutions] == ["饭局当天提前提醒腾出后备箱", "车内物品分区记录", "代驾模式一键整理"]
    # 时刻、卡在哪取主线车主的原话；主线车主没说怎么变通，这一栏空着（不拿别的车主的补）
    assert d.draft["when"] == {"text": "moment原话1", "node": 11, "source": "原话"}
    assert d.draft["stuck"]["text"] == "stuck原话1" and d.draft["cope"] is None
    assert d.draft["who"] == {"text": "做生意的车主，和客户吃完饭", "source": "推导"}
    f = d.fields
    assert f["mainScene"] == WORK and f["positioning"] == "工作" and f["insight"] == data["need"]
    assert f["featureLogic"] == "饭局当天提前提醒腾出后备箱" and f["pain"] == "要当场挪东西\n期望：不用当场腾挪"
    assert f["story"].startswith("[饭局后叫代驾，后备箱要当场腾空]\n\n那天饭局结束叫代驾。")
    assert f["subScene"] == "" and f["stage"] == "" and f["source"] == "社区论坛"
    assert not [i for i in d.issues if "车型" in i]


def test_assemble_flags_problems():
    g = Group("x", [voice(1, "a")])
    d = assemble(g, {"title": "", "need": "n", "solutions": [{"text": "只有一个"}], "direction": "外观设计",
                     "story": ["一段"], "valueTheme": "两个,值", "type": "奇怪"}, VOCAB, ["揽胜"])
    assert d.direction == "待定" and d.fields["type"] == "概念" and d.fields["valueTheme"] == "其他"
    assert any("标题为空" in i for i in d.issues)
    assert any("解法应为 2–3 个" in i for i in d.issues)
    assert any("用户故事应为 2–3 段" in i for i in d.issues)
    # 故事里写了别的车型：标出来
    d2 = assemble(g, {"title": "t", "need": "n", "solutions": [{"text": "a"}, {"text": "b"}], "direction": "身心关怀",
                      "story": ["比揽胜舒服。", "第二段。"]}, VOCAB, ["Panamera", "揽胜"])
    assert any("揽胜" in i for i in d2.issues)


def test_consolidated_names_only_merges_listed_groups():
    """整体再并只输出要合的组：没列出的需求名不变；不足 2 个有效编号的组、越界编号不认；一个编号在几组里按第一组。"""
    names = ["长途腰背酸痛需要缓解", "跑长途腰酸要放松", "叫代驾要腾后备箱", "冬天出门前想把车热好", "长途开完腰疼"]
    groups = [
        {"need": "长途开车腰背疲劳需要缓解", "items": [0, 1, 4, 1]},
        {"need": "只有一个", "items": [2]},
        {"need": "越界的不算", "items": [3, 99, "x"]},
        {"need": "重复编号", "items": [4, 3]},
        "不是组",
    ]
    final = consolidated_names(names, groups)
    assert final == {n: "长途开车腰背疲劳需要缓解" for n in (names[0], names[1], names[4])}
    assert consolidated_names(names, []) == {}


def test_topic_candidates():
    evals = [voice(i, f"o{i}", level=EVALUATION, theme="油耗", point="市区油耗" if i % 2 else "高速油耗",
                   direction="负向" if i % 3 == 0 else "正向", exp=f"油耗表现第{i}条，还算可以接受", posted=date(2026, 1, i))
             for i in range(1, 8)]
    evals += [voice(20, "x", level=EVALUATION, theme="外观", point="整体造型观感", exp="外观很大气，回头率高")]
    topics = topic_candidates(evals, total_owners=100)
    # 门槛 max(5, 100 × 2%) = 5 位：油耗 7 位够，外观 1 位不够
    assert [t["theme"] for t in topics] == ["油耗"]
    t = topics[0]
    assert t["owners"] == 7 and t["positive"] + t["negative"] >= 7
    assert {p["point"] for p in t["points"]} == {"市区油耗", "高速油耗"}
    # 代表原话来自不同车主，新的在前
    assert len({q["review_id"] for q in t["quotes"]}) == len(t["quotes"]) == 2
    # 范围内车主多时门槛跟着涨：1,000 位 → 20 位，7 位不够
    assert topic_candidates(evals, total_owners=1000) == []
