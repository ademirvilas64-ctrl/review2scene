"""受控词表与枚举校验（PLAN §6.7、附录 A）。"""

import json

from app.taxonomy import (
    GENERAL_MAIN_SCENE, GENERAL_POSITIONING, build_vocab, card_problems, domain_of, positioning_of,
    scene_label, stories_from_pages,
)


def good_card(**over):
    card = {
        "market": "高端（30-50万）,豪华（50万+）", "positioning": "家庭", "mainScene": "家庭 - 中长途出游",
        "subScene": "大家庭满员出行", "stage": "在车内 - 行驶中", "mainRole": "车主 - 中年家长", "mainSeat": "主驾",
        "otherRoles": "孩子,老人", "otherSeats": "二排", "valueTheme": "关怀陪伴", "userValue": "魅力 - 中需求",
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
    assert card_problems(good_card(), build_vocab()) == []


def test_card_problems_flag_each_bad_field():
    vocab = build_vocab()
    problems = card_problems(good_card(mainRole="宝妈", otherRoles="孩子,外星人", userValue="很需要"), vocab)
    assert any("主要角色「宝妈」" in p for p in problems)
    assert any("其他角色「外星人」" in p for p in problems)
    assert any("用户价值「很需要」" in p for p in problems)
    assert any("定位" in p for p in card_problems(good_card(positioning="工作"), vocab))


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
