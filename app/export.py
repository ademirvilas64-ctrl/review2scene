"""导出与入库（PLAN §7.7、§11）。

- CSV / XLSX：场景库 26 个字段按飞书多维表格的列名排列，后面追加 9 列（体验类型、来源车型、指向口碑数、
  原因、证据链接、与场景库关系、研究编号、要点、场景说明）。"场景未说明"的卡场景四列留空，场景说明列写明（v4.8）。飞书标签底表里有的字段用飞书列名；
  编号、标题、用户故事、痛点/期望、需求洞察和角色、位置四列用场景库网页上的叫法（标签底表里没有）。
- 补证据卡不新增，单独导出"追加证据清单"（XLSX 里是第二个工作表）。
- stories.json：26 个键按场景库顺序，扩展信息放在 _polarity / _breakdown / _provenance / _relation 里。
- 车主昵称默认不导出（场景库网页是公开的），勾选后才带上。
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from app.taxonomy import FIELD_NAMES

# (列名, 场景库字段)；类别列写飞书的取值（产品（已孵化标品）/ 概念 - …），stories.json 里仍是 产品 / 概念
FEISHU_COLUMNS: list[tuple[str, str]] = [
    ("编号", "id"), ("标题", "title"), ("用户故事", "story"), ("痛点/期望", "pain"), ("需求洞察", "insight"),
    ("市场级别", "market"), ("车型定位", "positioning"), ("用车场景", "mainScene"), ("子场景（可拓展）", "subScene"),
    ("主要角色", "mainRole"), ("主角位置", "mainSeat"), ("其他角色", "otherRoles"), ("其他位置", "otherSeats"),
    ("用车阶段", "stage"), ("信息来源", "source"), ("价值主题", "valueTheme"), ("用户价值KANO", "userValue"),
    ("类别", "type"), ("产品族", "productFamily"), ("产品子类", "productSubcategory"), ("功能逻辑", "featureLogic"),
    ("产品类型", "productType"), ("算力平台", "computePlatform"),
    ("行号", "row"), ("故事板", "storyboard"), ("旧标签", "oldTag"),
]
EXTRA_COLUMNS = ["体验类型", "来源车型", "指向口碑数", "原因", "证据链接", "与场景库关系", "研究编号", "要点", "场景说明"]
NO_SCENE_TEXT = "车主未说明场景"
APPEND_COLUMNS = [
    "场景库编号", "场景库卡片标题", "本平台卡片编号", "本平台卡片标题", "体验类型",
    "证据条数（指向口碑数）", "车主数", "来源车型", "原因", "证据链接", "研究编号",
]
NICKNAME_COLUMN = "车主昵称"
MAX_LINKS = 20

assert sorted(f for _, f in FEISHU_COLUMNS) == sorted(FIELD_NAMES), "导出列必须正好覆盖场景库 26 个字段"


def review_url(platform: str, show_id: str) -> str:
    if platform == "autohome":
        return f"https://k.autohome.com.cn/detail/view_{show_id}.html"
    return ""


def vehicles_text(card: dict[str, Any]) -> str:
    return "；".join(f"{v['name']}×{v['reviews']}" for v in card["vehicles"])


def reasons_text(card: dict[str, Any]) -> str:
    parts = []
    for n in card["nodes"]:
        if n["role"] != "原因":
            continue
        mark = n["label"].replace("原因", "") or "·"
        parts.append(f"{mark}{n['text']}（{n['owners']} 位车主{'，孤证' if n['owners'] == 1 else ''}）")
    return "；".join(parts)


def links_text(card: dict[str, Any]) -> str:
    links = card["links"]
    text = "\n".join(links[:MAX_LINKS])
    if len(links) > MAX_LINKS:
        text += f"\n…另有 {len(links) - MAX_LINKS} 条"
    return text


def relation_text(card: dict[str, Any]) -> str:
    refs = "、".join(f"#{r['id']}" for r in card["relation_refs"])
    if card["relation"] == "补证据":
        return f"补证据 {refs}".strip()
    if card["relation"] == "有相关":
        return f"有相关 {refs}".strip()
    return "新卡"


def card_row(card: dict[str, Any], include_nickname: bool) -> list[Any]:
    fields = card["fields"]
    row = [card["category"] if field == "type" else fields.get(field, "") for _, field in FEISHU_COLUMNS]
    row += [
        card["polarity"], vehicles_text(card), card["review_count"], reasons_text(card),
        links_text(card), relation_text(card), card["study_no"],
        card.get("point") or "", NO_SCENE_TEXT if not fields.get("mainScene") else "",
    ]
    if include_nickname:
        row.append("、".join(card["nicknames"]))
    return row


def append_rows(card: dict[str, Any], include_nickname: bool) -> list[list[Any]]:
    rows = []
    for ref in card["relation_refs"]:
        row = [
            ref["id"], ref.get("title", ""), card["no"], card["fields"]["title"], card["polarity"],
            card["review_count"], card["owner_count"], vehicles_text(card), reasons_text(card),
            links_text(card), card["study_no"],
        ]
        if include_nickname:
            row.append("、".join(card["nicknames"]))
        rows.append(row)
    return rows


def main_headers(include_nickname: bool) -> list[str]:
    return [h for h, _ in FEISHU_COLUMNS] + EXTRA_COLUMNS + ([NICKNAME_COLUMN] if include_nickname else [])


def append_headers(include_nickname: bool) -> list[str]:
    return APPEND_COLUMNS + ([NICKNAME_COLUMN] if include_nickname else [])


def split_cards(cards: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(新增候选, 补证据)。"""
    return [c for c in cards if c["relation"] != "补证据"], [c for c in cards if c["relation"] == "补证据"]


# ── 文件格式 ──────────────────────────────────────────────────────────────────

def _csv_safe(value: Any) -> Any:
    """防表格公式注入：以 = + @ 开头的文本前面加单引号。"""
    if isinstance(value, str) and value[:1] in ("=", "+", "@"):
        return "'" + value
    return value


def to_csv(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_csv_safe(v) for v in row])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # 带 BOM，Excel 打开中文不乱码


def to_xlsx(sheets: list[tuple[str, list[str], list[list[Any]]]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    wide = {"用户故事": 60, "痛点/期望": 30, "需求洞察": 30, "功能逻辑": 30, "原因": 40, "证据链接": 48}
    for title, headers, rows in sheets:
        ws = wb.create_sheet(title)
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append([None if v is None else v for v in row])
        for r in ws.iter_rows(min_row=2):
            for cell in r:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # 一律按文本存，"=" 开头也不当公式
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
        for i, h in enumerate(headers, 1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = wide.get(h, 16)
        ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def stories_json(cards: list[dict[str, Any]], include_nickname: bool) -> bytes:
    out = []
    for c in cards:
        item = {field: c["fields"].get(field, "") for field in FIELD_NAMES}
        item["_polarity"] = c["polarity"]
        item["_breakdown"] = [
            {"key": n["key"], "role": n["role"], "label": n["label"], "text": n["text"], "owners": n["owners"]}
            for n in c["nodes"]
        ]
        provenance: dict[str, Any] = {
            "study": c["study_no"],
            "vehicles": c["vehicles"],
            "reviewCount": c["review_count"],
            "ownerCount": c["owner_count"],
            "counterCount": c["counter_count"],
            "links": c["links"],
            "point": c.get("point") or "",
            "sceneNote": NO_SCENE_TEXT if not c["fields"].get("mainScene") else "",
        }
        if include_nickname:
            provenance["nicknames"] = c["nicknames"]
        item["_provenance"] = provenance
        item["_relation"] = {"relation": c["relation"], "refs": c["relation_refs"]}
        out.append(item)
    return json.dumps(out, ensure_ascii=False, indent=2).encode("utf-8")


# ── 从数据库取导出用的卡片 ─────────────────────────────────────────────────────

async def load_cards(conn, study_id: int, card_ids: list[int] | None) -> list[dict[str, Any]]:
    params: list[Any] = [study_id]
    where = "c.study_id = %s"
    if card_ids:
        where += " AND c.id = ANY(%s)"
        params.append(card_ids)
    cur = await conn.execute(
        f"""
        SELECT c.id, c.card_no, c.polarity, c.relation, c.relation_refs, c.category,
               c.market, c.positioning, c.main_scene, c.sub_scene, c.main_role, c.main_seat,
               c.other_roles, c.other_seats, c.stage, c.story, c.pain, c.source, c.insight,
               c.value_theme, c.user_value, c.card_type, c.product_subcategory, c.product_family,
               c.feature_logic, c.title, c.review_count, c.owner_count, c.counter_count, st.short_id, c.point
        FROM cards c JOIN studies st ON st.id = c.study_id
        WHERE {where} ORDER BY c.short_no
        """,
        params,
    )
    cards: dict[int, dict[str, Any]] = {}
    for r in await cur.fetchall():
        fields = dict(zip(
            ["market", "positioning", "mainScene", "subScene", "mainRole", "mainSeat", "otherRoles",
             "otherSeats", "stage", "story", "pain", "source", "insight", "valueTheme", "userValue", "type",
             "productSubcategory", "productFamily", "featureLogic", "title"],
            [v or "" for v in r[6:26]],
        ))
        fields.update({"id": r[1], "row": "", "productType": "", "computePlatform": "", "storyboard": "", "oldTag": ""})
        cards[r[0]] = {
            "id": r[0], "no": r[1], "polarity": r[2], "relation": r[3], "relation_refs": r[4] or [],
            "category": r[5] or "", "fields": fields, "review_count": r[26], "owner_count": r[27],
            "counter_count": r[28], "study_no": r[29], "point": r[30],
            "vehicles": [], "nodes": [], "links": [], "nicknames": [],
        }
    if not cards:
        return []
    ids = list(cards)
    cur = await conn.execute(
        "SELECT cv.card_id, s.name, cv.review_count, cv.owner_count FROM card_vehicles cv "
        "JOIN series s ON s.id = cv.series_id WHERE cv.card_id = ANY(%s) ORDER BY cv.review_count DESC, s.name",
        (ids,),
    )
    for card_id, name, reviews, owners in await cur.fetchall():
        cards[card_id]["vehicles"].append({"name": name, "reviews": reviews, "owners": owners})
    cur = await conn.execute(
        "SELECT card_id, node_key, role, label, text, owner_count FROM card_nodes "
        "WHERE card_id = ANY(%s) ORDER BY card_id, sort_order",
        (ids,),
    )
    for card_id, key, role, label, text, owners in await cur.fetchall():
        cards[card_id]["nodes"].append({"key": key, "role": role, "label": label, "text": text, "owners": owners})
    cur = await conn.execute(
        """
        SELECT DISTINCT ON (ce.card_id, r.id) ce.card_id, r.platform, r.show_id, r.username, r.post_time
        FROM card_evidence ce JOIN reviews r ON r.id = ce.review_id
        WHERE ce.card_id = ANY(%s) AND ce.kind = 'support'
        ORDER BY ce.card_id, r.id
        """,
        (ids,),
    )
    per_card: dict[int, list[tuple]] = {}
    for card_id, platform, show_id, username, post_time in await cur.fetchall():
        per_card.setdefault(card_id, []).append((post_time, platform, show_id, username))
    for card_id, rows in per_card.items():
        rows.sort(key=lambda x: x[0] or date.min, reverse=True)  # 新的在前，没日期的最后
        cards[card_id]["links"] = [review_url(p, s) for _, p, s, _ in rows]
        cards[card_id]["nicknames"] = sorted({u for *_, u in rows if u})
    return list(cards.values())
