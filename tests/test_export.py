"""导出（PLAN §7.7、§11）：飞书列名与 26 字段、附加列、昵称默认不导出、补证据单独成清单。"""

import csv
import io
import json

from openpyxl import load_workbook

from app.export import (
    EXTRA_COLUMNS, FEISHU_COLUMNS, IDEA_COLUMNS, MARK_COLUMNS, VOICE_COLUMNS, append_headers, append_rows, card_row,
    main_headers,
    missing_required, pick_voices, split_cards, stories_json, to_csv, to_xlsx, voice_text,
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
        "platforms": [{"platform": "autohome", "name": "汽车之家", "owners": 5},
                      {"platform": "xiaohongshu", "name": "小红书", "owners": 1}],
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
    # 26 个字段在最前，后面依次是辅助列、座舱 idea 的三列（v4.15）、典型原声；标记信息只有入库候选的导出带；
    # 昵称勾了才有，在最后
    assert headers == [h for h, _ in FEISHU_COLUMNS] + EXTRA_COLUMNS + IDEA_COLUMNS + VOICE_COLUMNS
    assert main_headers(False, marks=True) == headers + MARK_COLUMNS
    assert "车主昵称" not in headers and main_headers(True)[-1] == "车主昵称"
    assert main_headers(True, marks=True)[-4:] == MARK_COLUMNS + ["车主昵称"]


def test_card_row_values():
    row = dict(zip(main_headers(False), card_row(sample_card(), False)))
    assert row["类别"] == "概念 - 全场景安全"          # 飞书类别，不是 stories.json 的"概念"
    assert row["产品族"] == "00.  待孵化"               # 原始字符串的两个空格不动
    assert row["来源车型"] == "问界M9×3；蔚来ES9×2"
    assert row["来源平台"] == "汽车之家×5；小红书×1"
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


def test_scene_note_column_v410():
    """v4.10：每张卡都有用车场景，子场景、用车阶段、KANO 留空；场景说明写依据或通用卡的说明。"""
    general = sample_card(scene_note={
        "no_scene": 5, "general": 1, "scattered": [{"main": "工作 - 工作代步", "owners": 2}],
        "basis": [{"kind": "text", "quote": "小区车位很窄", "review": 1, "owners": 1}], "stated": 1,
    })
    general["fields"].update(subScene="", stage="", userValue="")
    row = dict(zip(main_headers(False), card_row(general, False)))
    assert (row["用车场景"], row["车型定位"], row["子场景（可拓展）"], row["用车阶段"], row["用户价值KANO"]) == (
        "通用 / 特殊场景", "个人,家庭,工作", "", "", "")
    assert row["场景说明"] == (
        "5 位车主未说明场景；1 位属于补能、停车等特殊情形；零散场景：工作 - 工作代步 2 位；依据：「小区车位很窄」")

    commute = sample_card(scene_note={
        "basis": [{"kind": "text", "quote": "每天上下班单程 40 公里", "review": 2, "owners": 1},
                  {"kind": "purpose", "purpose": "上下班", "owners": 2}], "stated": 3,
    })
    commute["fields"].update(mainScene="工作 - 工作代步", positioning="工作", subScene="", stage="")
    row = dict(zip(main_headers(False), card_row(commute, False)))
    assert row["场景说明"] == "依据：「每天上下班单程 40 公里」；购车用途：上下班"
    item = json.loads(stories_json([commute], False))[0]
    assert item["_provenance"]["sceneNote"] == row["场景说明"]


def test_scene_card_points_in_export():
    """场景卡（v4.11）没有单一要点，要点列写它包含的要点。"""
    card = sample_card(point=None, scene_note={"points": [{"point": "后排宽敞", "owners": 5}, {"point": "三排够用", "owners": 2}]})
    card["fields"].update(mainScene="家庭 - 中长途出游", positioning="家庭", subScene="", stage="")
    row = dict(zip(main_headers(False), card_row(card, False)))
    assert row["要点"] == "后排宽敞、三排够用"
    assert json.loads(stories_json([card], False))[0]["_provenance"]["point"] == "后排宽敞、三排够用"


def _review(rid, keys, day, owner, vehicle):
    return {"id": rid, "keys": set(keys), "date": day, "owner": owner, "vehicle": vehicle}


def test_pick_voices_prefers_other_owner_and_other_vehicle():
    """典型原声（PLAN §9 v4.12）：命中环节多的在前，其次日期新的；第二条必须是另一位车主，优先另一款车。"""
    from datetime import date

    reviews = [
        _review(1, "ab", date(2026, 7, 1), "u1", 101),
        _review(2, "abc", date(2026, 6, 1), "u1", 101),   # 命中最多：第一条
        _review(3, "ab", date(2026, 7, 3), "u1", 101),    # 同一位车主，不能当第二条
        _review(4, "ab", date(2026, 7, 2), "u2", 101),    # 另一位车主，同款车
        _review(5, "a", date(2026, 5, 1), "u3", 102),     # 另一位车主、另一款车：优先
    ]
    assert [r["id"] for r in pick_voices(reviews, "support")] == [2, 5]
    # 没有另一款车的：退回另一位车主里排最前的
    assert [r["id"] for r in pick_voices(reviews[:4], "support")] == [2, 4]
    # 只有一位车主：只出一条，不凑数
    assert [r["id"] for r in pick_voices(reviews[:3], "support")] == [2]
    # 反向声音只取一条；命中数相同时取日期新的；没日期的排最后
    assert [r["id"] for r in pick_voices([reviews[0], reviews[2], reviews[3]], "counter")] == [3]
    assert [r["id"] for r in pick_voices([_review(9, "a", None, "u1", 101), _review(8, "a", date(2026, 1, 1), "u2", 101)], "counter")] == [8]
    assert pick_voices([], "support") == [] and pick_voices([], "counter") == []


def test_pick_voices_prefers_other_point_and_continues_for_more():
    """v4.14：场景卡包含几个要点时，第二条优先另一个要点（先于另一款车）；n 给了就按同样的规则接着挑，前两条不变。"""
    from datetime import date

    def r(rid, keys, owner, vehicle, points):
        return {**_review(rid, keys, date(2026, 7, rid), owner, vehicle), "points": set(points)}

    reviews = [
        r(1, "abc", "u1", 101, ["冷热饮"]),
        r(2, "ab", "u2", 102, ["冷热饮"]),        # 另一款车，但要点一样
        r(3, "a", "u3", 101, ["容量"]),           # 另一个要点：先于只换了车款的 2
        r(4, "a", "u4", 102, ["容量"]),           # 另一个要点、另一款车：最优先
        r(5, "a", "u1", 102, ["温奶"]),           # 车主重复，不能要
    ]
    assert [x["id"] for x in pick_voices(reviews, "support")] == [1, 4]
    assert [x["id"] for x in pick_voices(reviews[:3], "support")] == [1, 3]
    assert [x["id"] for x in pick_voices(reviews, "support", 5)] == [1, 4, 2, 3]
    assert [x["id"] for x in pick_voices(reviews, "counter", 3)] == [1, 2, 4]  # 4 比 3 新


VOICE = {
    "lead": True, "tail": False, "text": "两边只剩十几公分。", "vehicle": "问界M9", "spec": "2026款",
    "date": "2026-07", "nickname": "千纸鹤0", "url": "https://k.autohome.com.cn/detail/view_show0.html",
}


def test_voice_text_marks_cuts_and_hides_nickname_by_default():
    assert voice_text(VOICE, False) == (
        "…两边只剩十几公分。\n—— 问界M9 2026款，2026-07\nhttps://k.autohome.com.cn/detail/view_show0.html")
    assert voice_text(VOICE, True).splitlines()[1] == "—— 问界M9 2026款，2026-07，千纸鹤0"
    # 整句引用、没有款型和日期和链接：不加省略号，空的不留行
    whole = {**VOICE, "lead": False, "tail": True, "spec": "", "date": "", "url": ""}
    assert voice_text(whole, False) == "两边只剩十几公分。…\n—— 问界M9"


def test_voice_text_signs_xiaohongshu_notes_by_title():
    """选到小红书笔记：落款写笔记标题和年月，带笔记链接；昵称照样默认不导出（v4.13）。"""
    note = {**VOICE, "platform": "xiaohongshu", "title": "ES8 带娃自驾 3000 公里 🚗", "spec": "",
            "url": "https://www.xiaohongshu.com/explore/abc?xsec_token=t&xsec_source=pc_search"}
    lines = voice_text(note, False).splitlines()
    assert lines[1] == "—— 小红书笔记《ES8 带娃自驾 3000 公里 🚗》，2026-07"
    assert lines[2].startswith("https://www.xiaohongshu.com/explore/abc")
    assert "千纸鹤0" not in voice_text(note, False)


def test_voice_and_mark_columns_in_row():
    from datetime import datetime, timezone

    card = sample_card(
        voices={"support": [VOICE], "counter": [{**VOICE, "text": "停车很轻松。", "lead": False}]},
        mark={"marked_at": datetime(2026, 11, 9, 17, 30, tzinfo=timezone.utc), "marker": "小王", "exported_at": None},
    )
    headers = main_headers(False, marks=True)
    row = dict(zip(headers, card_row(card, False, marks=True)))
    assert len(headers) == len(card_row(card, False, marks=True))
    assert row["典型原声 1"].startswith("…两边只剩十几公分。") and "千纸鹤0" not in row["典型原声 1"]
    assert row["典型原声 2"] == ""  # 只有一条支持的原声，第二格留空
    assert row["反向声音"].startswith("停车很轻松。")
    # 标记时间按北京时间写
    assert (row["标记时间"], row["标记人"], row["上次导出时间"]) == ("2026-11-10 01:30", "小王", "")
    assert headers[-3:] == MARK_COLUMNS
    # 勾了昵称：昵称列在最后，落款也带
    with_names = dict(zip(main_headers(True, marks=True), card_row(card, True, marks=True)))
    assert main_headers(True, marks=True)[-1] == "车主昵称" and with_names["车主昵称"] == "千纸鹤0、fg小文"
    assert "千纸鹤0" in with_names["典型原声 1"]
    # 普通导出不带标记三列，没有原声的卡三格都空
    plain = dict(zip(main_headers(False), card_row(sample_card(), False)))
    assert not set(MARK_COLUMNS) & set(plain)
    assert [plain[c] for c in VOICE_COLUMNS] == ["", "", ""]


def test_missing_required_ignores_optional_columns():
    """必填列缺失检查（PLAN §9 v4.12）：场景库允许为空的列（子场景、用车阶段、KANO 等）为空不算缺。"""
    headers = main_headers(False, marks=True)
    card = sample_card(voices={"support": [VOICE, VOICE], "counter": []}, mark={"marker": "小王"})
    row = card_row(card, False, marks=True)
    missing = missing_required(headers, row)
    # 样例卡没填的必填字段会被点名；允许为空的列不会
    assert "反向声音" not in missing and "上次导出时间" not in missing and "故事板" not in missing
    assert "标记时间" in missing  # 样例里没给标记时间
    blank = dict(zip(headers, row))
    assert all(blank[h] in ("", None) for h in missing)
    filled = [v if v not in ("", None) else "x" for v in row]
    assert missing_required(headers, filled) == []
    # 可选列全空也不算缺
    only_optional = [("" if h in ("子场景（可拓展）", "用车阶段", "用户价值KANO", "原因") else "x") for h in headers]
    assert missing_required(headers, only_optional) == []


def test_idea_row_values():
    """座舱 idea（v4.15）：同样的 26 列；体验类型写「座舱 idea」，要点写用户需求，场景说明写主线车主的时刻原话和
    也出现在的场景，另有 3.0 方向、其他解法、证据三列；这三列场景卡留空、不算缺必填。"""
    idea = sample_card(
        kind="idea", need="饭局后叫代驾，后备箱要当场腾空，需要更好地管理车里的物品",
        solutions=[{"text": "饭局当天提前提醒腾出后备箱"}, {"text": "车内物品分区记录"}, {"text": "代驾模式一键整理"}],
        agent_direction="座舱空间服务", evidence_level="story",
        also_scenes=[{"scene": "工作 - 正式商务接送", "owners": 1}],
        draft={"when": {"text": "经常喊代驾的时候", "source": "原话"}, "pain": {"text": "要当场挪东西", "source": "推导"}},
    )
    headers = main_headers(False)
    row = dict(zip(headers, card_row(idea, False)))
    assert row["体验类型"] == "座舱 idea"
    assert row["要点"] == idea["need"]
    assert row["场景说明"] == "主线车主：「经常喊代驾的时候」；也出现在：工作 - 正式商务接送 1 位"
    assert row["3.0 方向"] == "座舱空间服务" and row["证据"] == "有故事"
    assert row["其他解法"] == "2. 车内物品分区记录\n3. 代驾模式一键整理"
    card = dict(zip(headers, card_row(sample_card(), False)))
    assert card["3.0 方向"] == card["其他解法"] == card["证据"] == ""
    assert not set(IDEA_COLUMNS) & set(missing_required(headers, card_row(sample_card(), False)))
    item = json.loads(stories_json([idea], False))[0]
    assert item["_idea"]["direction"] == "座舱空间服务" and item["_idea"]["draft"]["when"] == "经常喊代驾的时候"
    assert "_idea" not in json.loads(stories_json([sample_card()], False))[0]


def test_pick_voices_main_first():
    """座舱 idea 的典型原声：主线车主那条排第一，不管命中环节多少。"""
    reviews = [
        {"id": 1, "keys": {"exp", "moment", "cope"}, "date": None, "owner": "a", "vehicle": "x"},
        {"id": 2, "keys": {"exp"}, "date": None, "owner": "b", "vehicle": "x"},
    ]
    assert [r["id"] for r in pick_voices(reviews, "support", 2)] == [1, 2]
    assert [r["id"] for r in pick_voices(reviews, "support", 2, first=2)] == [2, 1]
