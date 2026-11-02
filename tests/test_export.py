"""导出（PLAN §7.7、§11）：飞书列名与 26 字段、附加列、昵称默认不导出、补证据单独成清单。"""

import csv
import io
import json

from openpyxl import load_workbook

from app.export import (
    EXTRA_COLUMNS, FEISHU_COLUMNS, append_headers, append_rows, card_row, main_headers, split_cards,
    stories_json, to_csv, to_xlsx,
)
from app.taxonomy import FIELD_NAMES


def sample_card(**over):
    fields = {f: "" for f in FIELD_NAMES}
    fields.update({
        "id": "R2S-12-05", "title": "窄车位停好后，家人下车难", "story": "[窄车位停好后，家人下车难]\n\n第一段\n\n第二段",
        "pain": "=1+1 不是公式", "mainScene": "通用 / 特殊场景", "subScene": "复杂停车环境",
        "stage": "在车内 - 准备下车", "positioning": "个人,家庭,工作", "type": "概念", "productFamily": "00.  待孵化",
        "source": "社区论坛",
    })
    card = {
        "id": 1, "no": "R2S-12-05", "study_no": "R2S-12", "polarity": "不满", "relation": "有相关",
        "relation_refs": [{"id": "68", "title": "停进狭小的车位"}, {"id": "192", "title": "…"}],
        "category": "概念 - 全场景安全", "fields": fields, "review_count": 6, "owner_count": 6, "counter_count": 1,
        "vehicles": [{"name": "问界M9", "reviews": 3, "owners": 3}, {"name": "蔚来ES9", "reviews": 2, "owners": 2}],
        "nodes": [
            {"key": "r1", "role": "原因", "label": "原因①", "text": "车身偏宽", "owners": 3},
            {"key": "r2", "role": "原因", "label": "原因②", "text": "车位窄", "owners": 1},
            {"key": "exp", "role": "体验", "label": "体验", "text": "开门受限", "owners": 3},
        ],
        "links": [f"https://k.autohome.com.cn/detail/view_{i}.html" for i in range(25)],
        "nicknames": ["千纸鹤0", "fg小文"],
        "point": "窄车位下车",
    }
    card.update(over)
    return card


def test_columns_cover_26_fields_in_feishu_names():
    assert len(FEISHU_COLUMNS) == 26
    assert {f for _, f in FEISHU_COLUMNS} == set(FIELD_NAMES)
    headers = main_headers(False)
    for name in ("市场级别", "车型定位", "用车场景", "子场景（可拓展）", "用车阶段", "用户价值KANO", "类别", "产品族"):
        assert name in headers
    assert headers[-len(EXTRA_COLUMNS):] == EXTRA_COLUMNS
    assert "车主昵称" not in headers and main_headers(True)[-1] == "车主昵称"


def test_card_row_values():
    row = dict(zip(main_headers(False), card_row(sample_card(), False)))
    assert row["类别"] == "概念 - 全场景安全"          # 飞书类别，不是 stories.json 的"概念"
    assert row["产品族"] == "00.  待孵化"               # 原始字符串的两个空格不动
    assert row["来源车型"] == "问界M9×3；蔚来ES9×2"
    assert row["原因"] == "①车身偏宽（3 位车主）；②车位窄（1 位车主，孤证）"
    assert row["与场景库关系"] == "有相关 #68、#192"
    assert row["证据链接"].count("\n") == 20 and row["证据链接"].endswith("…另有 5 条")
    assert row["研究编号"] == "R2S-12"
    assert row["要点"] == "窄车位下车" and row["场景说明"] == ""


def test_nickname_only_when_asked():
    assert "千纸鹤0" not in json.dumps(card_row(sample_card(), False), ensure_ascii=False)
    assert card_row(sample_card(), True)[-1] == "千纸鹤0、fg小文"
    assert b"nicknames" not in stories_json([sample_card()], False)
    assert "千纸鹤0" in stories_json([sample_card()], True).decode()


def test_evidence_cards_go_to_append_list():
    cards = [sample_card(), sample_card(no="R2S-12-06", relation="补证据", relation_refs=[{"id": "68", "title": "停进狭小的车位"}])]
    new, evidence = split_cards(cards)
    assert [c["no"] for c in new] == ["R2S-12-05"] and [c["no"] for c in evidence] == ["R2S-12-06"]
    rows = append_rows(evidence[0], False)
    assert dict(zip(append_headers(False), rows[0]))["场景库编号"] == "68"


def test_csv_has_bom_and_blocks_formulas():
    data = to_csv(main_headers(False), [card_row(sample_card(), False)])
    assert data.startswith("﻿".encode())
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert rows[1][rows[0].index("痛点/期望")] == "'=1+1 不是公式"
    assert rows[1][rows[0].index("用户故事")] == "[窄车位停好后，家人下车难]\n\n第一段\n\n第二段"


def test_xlsx_two_sheets_and_text_cells():
    data = to_xlsx([("场景卡", main_headers(False), [card_row(sample_card(), False)]), ("追加证据清单", append_headers(False), [])])
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["场景卡", "追加证据清单"]
    ws = wb["场景卡"]
    headers = [c.value for c in ws[1]]
    cell = ws.cell(2, headers.index("痛点/期望") + 1)
    assert cell.value == "=1+1 不是公式" and cell.data_type == "s"


def test_stories_json_shape():
    item = json.loads(stories_json([sample_card()], False))[0]
    assert list(item)[:26] == FIELD_NAMES
    assert item["type"] == "概念"
    assert set(list(item)[26:]) == {"_polarity", "_breakdown", "_provenance", "_relation"}
    assert item["_relation"] == {"relation": "有相关", "refs": sample_card()["relation_refs"]}


def test_card_without_scene_is_marked():
    card = sample_card()
    for k in ("positioning", "mainScene", "subScene", "stage"):
        card["fields"][k] = ""
    row = dict(zip(main_headers(False), card_row(card, False)))
    assert row["用车场景"] == "" and row["场景说明"] == "车主未说明场景"
    item = json.loads(stories_json([card], False))[0]
    assert item["mainScene"] == "" and item["_provenance"]["sceneNote"] == "车主未说明场景"
