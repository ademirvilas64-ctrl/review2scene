"""受控词表与枚举校验（PLAN §6.7、附录 A）。"""

import json

from app.taxonomy import (
    GENERAL_MAIN_SCENE, GENERAL_POSITIONING, build_vocab, card_problems, domain_of, positioning_of,
    scene_label, scene_order, stories_from_pages,
)


def good_card(**over):
    """v4.10 的卡：只有用车场景，子场景、用车阶段、用户价值留空。"""
    card = {
        "market": "高端（30-50万）,豪华（50万+）", "positioning": "家庭", "mainScene": "家庭 - 中长途出游",
        "subScene": "", "stage": "", "mainRole": "车主 - 中年家长", "mainSeat": "主驾",
        "otherRoles": "孩子,老人", "otherSeats": "二排", "valueTheme": "关怀陪伴", "userValue": "",
        "type": "概念", "productSubcategory": "出行补给管家", "productFamily": "00.  待孵化",
    }
    card.update(over)
    return card


def test_irregular_spaces_are_kept():
    vocab = build_vocab()
    assert "远离车-  未出发" in vocab.stages
    assert "靠近车 -  进入车" in vocab.stages
    assert "远离车- 未出发" not in vocab.stages  # 不"修正"原始字符串


def test_positioning_follows_main_scene_prefix():
    assert positioning_of("家庭 - 中长途出游") == "家庭"
    assert positioning_of(GENERAL_MAIN_SCENE) == GENERAL_POSITIONING == "个人,家庭,工作"
    assert domain_of(GENERAL_MAIN_SCENE) == "通用"
    assert scene_label("工作 - 正式商务接送") == "正式商务接送"


def test_scene_parent_child_check():
    vocab = build_vocab()
    assert vocab.scene_ok("通用 / 特殊场景", "复杂停车环境", "在车内 - 准备下车")
    assert not vocab.scene_ok("家庭 - 中长途出游", "复杂停车环境", "在车内 - 行驶中")
    assert not vocab.scene_ok("家庭 - 中长途出游", "大家庭满员出行", "行驶中")
    # 主场景写错、子场景只属于一个主场景时按子场景纠正
    assert vocab.fix_scene("家庭 - 中长途出游", "复杂停车环境", "在车内 - 行驶中") == (
        "通用 / 特殊场景", "复杂停车环境", "在车内 - 行驶中")
    assert vocab.fix_scene("家庭 - 中长途出游", "不存在的子场景", "在车内 - 行驶中") is None


def test_library_combos_extend_parents():
    vocab = build_vocab()
    assert not vocab.scene_ok("家庭 - 家人日常接送", "小月龄宝宝出门", "在车内 - 行驶中")
    library = [{"mainScene": "家庭 - 家人日常接送", "subScene": "小月龄宝宝出门"}]
    assert build_vocab(library).scene_ok("家庭 - 家人日常接送", "小月龄宝宝出门", "在车内 - 行驶中")


def test_card_problems_pass_for_valid_card():
    vocab = build_vocab()
    assert card_problems(good_card(), vocab) == []
    # 通用卡、价值主题"其他"也合规；v4.10 前带子场景和阶段的卡照旧按父子关系校验
    assert card_problems(good_card(mainScene=GENERAL_MAIN_SCENE, positioning=GENERAL_POSITIONING, valueTheme="其他"),
                         vocab) == []
    assert card_problems(good_card(subScene="大家庭满员出行", stage="在车内 - 行驶中"), vocab) == []
    assert any("场景单元不合法" in p for p in card_problems(good_card(subScene="复杂停车环境", stage="在车内 - 行驶中"), vocab))


def test_card_problems_flag_each_bad_field():
    vocab = build_vocab()
    problems = card_problems(good_card(mainRole="宝妈", otherRoles="孩子,外星人", userValue="很需要"), vocab)
    assert any("主要角色「宝妈」" in p for p in problems)
    assert any("其他角色「外星人」" in p for p in problems)
    assert not any("用户价值" in p for p in problems)  # 用户价值 KANO 停用，不再校验
    assert any("定位" in p for p in card_problems(good_card(positioning="工作"), vocab))
    assert "用车场景为空" in card_problems(good_card(mainScene="", positioning=""), vocab)
    assert any("用车场景「家庭 - 自驾」" in p for p in card_problems(good_card(mainScene="家庭 - 自驾"), vocab))


def test_value_theme_is_one_need():
    """价值主题 = 需求类别：必须有、只能一个，10 个值加"其他"（PLAN §6.7 v4.10）。"""
    vocab = build_vocab()
    assert vocab.value_theme_options[-1] == "其他" and len(vocab.value_theme_options) == 11
    assert "价值主题为空" in card_problems(good_card(valueTheme=""), vocab)
    assert any("只能填一个" in p for p in card_problems(good_card(valueTheme="关怀陪伴、便利效率"), vocab))
    assert any("价值主题「省心」" in p for p in card_problems(good_card(valueTheme="省心"), vocab))


def test_main_scene_names_and_order():
    vocab = build_vocab()
    assert vocab.main_scene("通用/特殊场景") == GENERAL_MAIN_SCENE  # 只忽略空白差异
    assert vocab.main_scene(" 工作 - 工作代步") == "工作 - 工作代步"
    assert vocab.main_scene("工作代步") is None and vocab.main_scene(None) is None
    order = scene_order(vocab.main_scenes)
    assert [domain_of(m) for m in order] == ["工作"] * 3 + ["家庭"] * 3 + ["个人"] * 3 + ["通用"]
    assert order[:3] == ["工作 - 工作代步", "工作 - 休闲商务社交", "工作 - 正式商务接送"]


def test_product_and_concept_rules():
    vocab = build_vocab()
    product = good_card(type="产品", productSubcategory="遗留物监测", productFamily="05. 离车安全")
    assert card_problems(product, vocab) == []
    assert any("产品族" in p for p in card_problems({**product, "productFamily": "01. 上车仪式"}, vocab))
    assert any("现有产品" in p for p in card_problems({**product, "productSubcategory": "瞎编的产品"}, vocab))
    assert any("待孵化" in p for p in card_problems(good_card(productFamily="00. 待孵化"), vocab))


def test_stories_from_pages():
    stories = [{"id": "71", "title": "长途出行前与孩子的铺垫", "mainScene": "家庭 - 中长途出游"}]
    html = "<script>const MAIN_ORDER = ['a'];\nconst STORIES = " + json.dumps(stories, ensure_ascii=False) + ";\n</script>"
    assert stories_from_pages(html) == stories
