"""研究概述的格式核对（PLAN §6.12 v4.17）：一段话，150–200 字，没有数字、引号原话、平台术语。"""

from app.stages.overview import check_overview

GOOD = ("口碑主要来自Panamera车主，他们多是自己开车上下班、出差，周末也常带家人出门。用下来最痛的是座椅：坐久了腰背酸，"
        "跑长途尤其难受；其次是车里放不下东西，手机、随身小物件和后备箱都不够用；再就是车身大、底盘低，下地库、窄路掉头、"
        "过陡坡都提心吊胆。一家人出门坐不下、车里不够安静、车机操作不顺手，也有不少人提到。迈巴赫车主更多拿它商务出行，"
        "抱怨主要是车太大不好开。")


def test_good_paragraph_passes():
    assert check_overview(GOOD) == []


def test_each_rule():
    assert any("字数" in p for p in check_overview("座椅太硬。"))
    assert any("数字" in p for p in check_overview(GOOD.replace("周末", "129 位车主周末")))
    assert any("数字" in p for p in check_overview(GOOD.replace("周末", "九成周末") + "约占８０％"))
    assert any("引号" in p for p in check_overview(GOOD.replace("坐久了腰背酸", "「开高速全给我断腰」")))
    assert any("术语" in p for p in check_overview(GOOD.replace("也有不少人提到", "也有故事级的原声提到")))
    assert any("一段话" in p for p in check_overview(GOOD.replace("。用下来", "。\n用下来")))
