"""车型模糊搜索（PLAN §5.1 v4.14）的回归样例：用存下来的汽车之家车型库样本，不联网。

样本 tests/fixtures/autohome_catalog.json 是 2026-11-16 取的全量车型库：[车系编号, 品牌, 厂商, 车系名, 在售]。
汽车之家改了车系名、新车上市后，个别名次可能变，样例按「应该出现 / 应该排在谁前面」写，不写死全部顺序。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.sources.autohome import parse_catalog
from app.vehicle_search import CatalogIndex, hit_dict, match_studies, normalize, pinyin_of

FIXTURE = Path(__file__).parent / "fixtures" / "autohome_catalog.json"


@pytest.fixture(scope="module")
def index() -> CatalogIndex:
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return CatalogIndex.from_rows(
        {"seriesid": sid, "brand": brand, "factory": factory, "name": name, "on_sale": on_sale}
        for sid, brand, factory, name, on_sale in rows
    )


def names(index: CatalogIndex, query: str, studied=frozenset()) -> list[str]:
    hits, _ = index.search(query, studied)
    return [h.entry.name for h in hits]


# (输入, 必须排第一的车系)：PLAN §1.2 历史上失败的 6 个车名，加上方案 v4.14 E1 表里的输入
FIRST = [
    ("坦克300", "坦克300"), ("坦克 300", "坦克300"), ("奔驰S", "奔驰S级"), ("奔驰s级", "奔驰S级"),
    ("奔驰S级", "奔驰S级"), ("保时捷911", "保时捷911"),
    ("古斯特", "古思特"), ("wenjie m9", "问界M9"), ("WENJIE M9", "问界M9"), ("N9", "腾势N9"),
    ("ES8", "蔚来ES8"), ("ＥＳ８", "蔚来ES8"), ("蔚来 ES8", "蔚来ES8"), ("AITO问界M9", "问界M9"),
    ("问介M9", "问界M9"), ("benz s", "奔驰S级"), ("大G", "奔驰G级"), ("gusite", "古思特"),
]


@pytest.mark.parametrize("query,first", FIRST)
def test_first_hit(index, query, first):
    assert names(index, query)[:1] == [first], names(index, query)[:5]


def test_brand_lists_whole_lineup(index):
    """只输品牌：列出这个品牌全系，在售在前、停售在后。"""
    hits, total = index.search("问界")
    assert total == 5 and {h.entry.name for h in hits} == {"问界M5", "问界M6", "问界M7", "问界M8", "问界M9"}
    assert all(hit_dict(h)["match"] == "brand" for h in hits)

    rolls = names(index, "劳斯莱斯")
    assert "古思特" in rolls and "库里南" in rolls and rolls[-1] == "曜影"  # 曜影停售，排最后
    assert names(index, "劳斯")[:6] == rolls[:6]  # 品牌名打一半也行
    assert "理想L9" in names(index, "理想")  # 品牌叫「理想汽车」


def test_model_fragment_whole_token_first(index):
    """只输型号：包含它的都出来；型号整段对上的（M9）在前，M90、EM90 在后；停售的排在在售的后面。"""
    found = names(index, "M9")
    assert "问界M9" in found
    whole = [n for n in found if n.endswith("M9")]
    partial = [n for n in found if not n.endswith("M9")]
    assert found == whole + partial and {"长安睿行M90", "沃尔沃EM90"} <= set(partial)
    assert whole[-1] == "奔腾M9"  # 停售
    # 研究过的车排在同档的前面
    assert names(index, "M9", studied={7207})[0] == "问界M9"


def test_n9_has_no_wenjie(index):
    """方案「需要你定的」第 1 条：有直接命中时只出直接命中的，「N9」不带出问界M9。"""
    found = names(index, "N9")
    assert found[0] == "腾势N9" and "问界M9" not in found


def test_alias_and_reason(index):
    hits, _ = index.search("华为")
    found = {h.entry.name for h in hits}
    assert {"问界M9", "智界R7"} <= found
    assert all(hit_dict(h)["match"] == "alias" and "华为" in hit_dict(h)["reason"] for h in hits)
    gust = index.search("古斯特")[0][0]
    assert hit_dict(gust)["match"] == "pinyin" and hit_dict(gust)["reason"] == "按读音匹配"


def test_limit_and_total(index):
    hits, total = index.search("奔驰")
    assert len(hits) == 30 and total > 30


def test_no_hit_suggestions(index):
    """一个都没对上：「你是不是要找」只差一个字的；乱打的字没有建议。"""
    assert index.search("坦克301") == ([], 0)
    assert "坦克300" in [e.name for e in index.suggest("坦克301")]
    assert index.search("qqqqzzzz") == ([], 0) and index.suggest("qqqqzzzz") == []


def test_normalize_and_pinyin():
    assert normalize("  Ｍ９ ") == "m9" and normalize("AITO·问界 M-9") == "aito问界m9"
    assert pinyin_of("问界M9") == ("wenjiem9", "wjm9")
    assert pinyin_of("古斯特")[0] == pinyin_of("古思特")[0]


def test_parse_catalog_gbk_and_stopped():
    raw = (
        'var listCompare$100= [{"I":54,"N":"劳斯莱斯","L":"L","List":[{"I":91,"N":"劳斯莱斯",'
        '"List":[{"I":836,"N":"古思特"},{"I":3838,"N":"曜影(停售)"}]}]},'
        '{"I":609,"N":"AITO 问界","L":"A","List":[{"I":1,"N":"AITO 问界","List":[{"I":7207,"N":"问界M9"}]},'
        '{"I":2,"N":"赛力斯","List":[{"I":7207,"N":"问界M9"}]}]}];'
    ).encode("gbk")
    rows = parse_catalog(raw)
    assert [(r["seriesid"], r["name"], r["brand"], r["on_sale"]) for r in rows] == [
        (836, "古思特", "劳斯莱斯", True), (3838, "曜影", "劳斯莱斯", False), (7207, "问界M9", "AITO 问界", True),
    ]
    with pytest.raises(ValueError):
        parse_catalog(b"<html>not a catalog</html>")


def test_match_studies():
    studies = [
        {"id": 6, "short_id": "R2S-6", "initiator": "张三", "series": [(4427, "蔚来ES8", "蔚来")]},
        {"id": 4, "short_id": "R2S-4", "initiator": None, "series": [(162, "保时捷911", "保时捷")]},
        {"id": 12, "short_id": "R2S-12", "initiator": "李四", "series": [(7207, "问界M9", "AITO 问界"),
                                                                          (836, "古思特", "劳斯莱斯")]},
    ]
    assert match_studies("", studies) == [6, 4, 12]
    assert match_studies("问界", studies) == [12]
    assert match_studies("古斯特", studies) == [12]      # 读音
    assert match_studies("es8", studies) == [6]
    assert match_studies("R2S-6", studies) == [6]
    assert match_studies("r2s1", studies) == [12]       # 编号打一半
    assert match_studies("4", studies) == [4]
    assert match_studies("张三", studies) == [6]
    assert match_studies("lisi", studies) == [12]       # 发起人拼音
    assert match_studies("理想", studies) == []
