"""导出与入库（PLAN §7.7、§11）。

- CSV / XLSX：场景库 26 个字段按飞书多维表格的列名排列，后面追加 9 列（体验类型、来源车型、指向口碑数、
  原因、证据链接、与场景库关系、研究编号、要点、场景说明）。v4.10 起每张卡都有用车场景，子场景、用车阶段、
  用户价值KANO 留空；场景说明列写场景依据，通用卡写没说明场景的车主数等（app/scenes.py）。
  v4.10 前"场景未说明"的卡场景四列为空，场景说明写"车主未说明场景"。飞书标签底表里有的字段用飞书列名；
  编号、标题、用户故事、痛点/期望、需求洞察和角色、位置四列用场景库网页上的叫法（标签底表里没有）。
- 补证据卡不新增，单独导出"追加证据清单"（XLSX 里是第二个工作表）。
- stories.json：26 个键按场景库顺序，扩展信息放在 _polarity / _breakdown / _provenance / _relation 里。
- 车主昵称默认不导出（场景库网页是公开的），勾选后才带上。
- 典型原声（v4.12）：每张卡 2 条支持的 + 1 条反向的车主原话，逐字摘录、不改写，供人工改写时参照。
  挑选和详情页原文区的排序一致；三处导出（单个研究、合并查看、入库候选）的列相同，入库候选另有 3 列标记信息。
- 来源平台（v4.13）：「来源平台」列写各平台的车主数（汽车之家×12；小红书×3）；证据链接里小红书写笔记链接；
  典型原声选到小红书笔记时落款写「小红书笔记《标题》，2026-08」。
- 座舱 idea（v4.15，PLAN §6.11）：和场景卡同一张表、同样的 26 列（用户故事以主线车主为准、痛点/期望是草稿的痛点和
  期望的结果、需求洞察是用户需求、功能逻辑是第一个解法）；体验类型写「座舱 idea」，要点写用户需求，场景说明写
  主线车主的时刻原话和也出现在的场景；另加三列 3.0 方向、其他解法、证据（场景卡留空）。典型原声主线车主在前。
- 座舱 idea 的原声挑法（v4.17，PLAN §7.7）：和 Idea 长条上露的两条一致，见 pick_idea_voices。
"""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from app.api.common import PLATFORM_NAMES
from app.scenes import scene_note_text
from app.sources.xiaohongshu import note_url
from app.stages.quotes import ROLE_PRIORITY, snippet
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
EXTRA_COLUMNS = ["体验类型", "来源车型", "来源平台", "指向口碑数", "原因", "证据链接", "与场景库关系", "研究编号", "要点", "场景说明"]
APPEND_COLUMNS = [
    "场景库编号", "场景库卡片标题", "本平台卡片编号", "本平台卡片标题", "体验类型",
    "证据条数（指向口碑数）", "车主数", "来源车型", "来源平台", "原因", "证据链接", "研究编号",
]
VOICE_COLUMNS = ["典型原声 1", "典型原声 2", "反向声音"]
IDEA_COLUMNS = ["3.0 方向", "其他解法", "证据"]  # 座舱 idea 才有（v4.15），场景卡留空
EVIDENCE_LABELS = {"story": "有故事", "clue": "只有线索"}
MARK_COLUMNS = ["标记时间", "标记人", "上次导出时间"]  # 只有入库候选的导出带
NICKNAME_COLUMN = "车主昵称"
MAX_LINKS = 20
VOICE_CONTEXT = 80  # 典型原声：命中句前后各取多少字
# 座舱 idea 的原声（v4.17）：说清了「卡在哪」或者是不满 / 不及预期的，才算贴题
STUCK_KEY = "stuck"
NEG_POLARITIES = {"不满", "不及预期"}
STORY_LEVEL = "故事级"
# 长条上只铺高亮部分：两段高亮之间只隔这么几个字时把中间的字带上，读起来不断开
BRIDGE_CHARS = 6
BEIJING = timezone(timedelta(hours=8))
# 允许为空的列（方案 v4.12 第四节）；其余列缺了内容会在「导出说明」里列出来
OPTIONAL_COLUMNS = {
    "子场景（可拓展）", "用车阶段", "用户价值KANO", "其他角色", "其他位置", "产品类型", "算力平台", "行号", "故事板",
    "旧标签", "反向声音", "原因", "上次导出时间", NICKNAME_COLUMN, *IDEA_COLUMNS,
}

assert sorted(f for _, f in FEISHU_COLUMNS) == sorted(FIELD_NAMES), "导出列必须正好覆盖场景库 26 个字段"


def review_url(platform: str, show_id: str, xhs_token: str | None = None) -> str:
    if platform == "autohome":
        return f"https://k.autohome.com.cn/detail/view_{show_id}.html"
    if platform == "xiaohongshu":
        return note_url(show_id, xhs_token)
    return ""


PLATFORM_ORDER = ("autohome", "xiaohongshu")


def vehicles_text(card: dict[str, Any]) -> str:
    return "；".join(f"{v['name']}×{v['reviews']}" for v in card["vehicles"])


def platforms_text(card: dict[str, Any]) -> str:
    return "；".join(f"{p['name']}×{p['owners']}" for p in card["platforms"])


async def load_platform_owners(conn, card_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """每张卡的来源构成：各平台支持证据里的车主数（一位小红书作者算一位车主），汽车之家在前。"""
    cur = await conn.execute(
        """
        SELECT ce.card_id, r.platform, count(DISTINCT coalesce(r.author_id, r.username, 'review:' || r.id))
        FROM card_evidence ce JOIN reviews r ON r.id = ce.review_id
        WHERE ce.card_id = ANY(%s) AND ce.kind = 'support'
        GROUP BY 1, 2
        """,
        (card_ids,),
    )
    out: dict[int, list[dict[str, Any]]] = defaultdict(list)
    rank = {p: i for i, p in enumerate(PLATFORM_ORDER)}
    for card_id, platform, owners in sorted(await cur.fetchall(), key=lambda r: (r[0], rank.get(r[1], 9))):
        out[card_id].append({"platform": platform, "name": PLATFORM_NAMES.get(platform, platform), "owners": owners})
    return dict(out)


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


def point_text(card: dict[str, Any]) -> str:
    """要点：通用卡是一个要点；场景卡（v4.11）写包含的要点，用顿号隔开；座舱 idea（v4.15）写用户需求。"""
    if card.get("kind") == "idea":
        return card.get("need") or ""
    points = (card.get("scene_note") or {}).get("points") or []
    return card.get("point") or "、".join(p["point"] for p in points)


def idea_scene_text(card: dict[str, Any]) -> str:
    """座舱 idea 的场景说明：主线车主交代时刻的原话，也出现在哪些场景；都没有时写原声没交代具体场景。"""
    parts = []
    when = ((card.get("draft") or {}).get("when") or {}).get("text")
    if when:
        parts.append(f"主线车主：「{when}」")
    also = card.get("also_scenes") or []
    if also:
        parts.append("也出现在：" + "；".join(f"{a['scene']} {a['owners']} 位" for a in also))
    return "；".join(parts) or "车主原声都没交代具体场景"


def idea_cells(card: dict[str, Any]) -> list[str]:
    if card.get("kind") != "idea":
        return ["", "", ""]
    solutions = [s.get("text", "") for s in card.get("solutions") or []][1:]
    return [card.get("agent_direction") or "", "\n".join(f"{i}. {s}" for i, s in enumerate(solutions, 2)),
            EVIDENCE_LABELS.get(card.get("evidence_level") or "", "")]


def voice_text(voice: dict[str, Any], include_nickname: bool) -> str:
    """一条典型原声：原话片段（前后有省略的加省略号）、落款（车型 款型，年月；小红书写笔记标题）、原文链接。"""
    quote = ("…" if voice["lead"] else "") + voice["text"] + ("…" if voice["tail"] else "")
    if voice.get("platform") == "xiaohongshu":
        by = f"小红书笔记《{voice.get('title') or '无标题'}》"
    else:
        by = " ".join(x for x in (voice["vehicle"], voice["spec"]) if x)
    if voice["date"]:
        by += f"，{voice['date']}"
    if include_nickname and voice["nickname"]:
        by += f"，{voice['nickname']}"
    return "\n".join(x for x in (quote, f"—— {by}", voice["url"]) if x)


def voice_cells(card: dict[str, Any], include_nickname: bool) -> list[str]:
    voices = card.get("voices") or {}
    support = [voice_text(v, include_nickname) for v in voices.get("support") or []]
    counter = [voice_text(v, include_nickname) for v in voices.get("counter") or []]
    return [*(support + ["", ""])[:2], (counter + [""])[0]]


def time_text(value: datetime | None) -> str:
    return value.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M") if value else ""


def card_row(card: dict[str, Any], include_nickname: bool, marks: bool = False) -> list[Any]:
    fields = card["fields"]
    row = [card["category"] if field == "type" else fields.get(field, "") for _, field in FEISHU_COLUMNS]
    idea = card.get("kind") == "idea"
    row += [
        "座舱 idea" if idea else card["polarity"], vehicles_text(card), platforms_text(card), card["review_count"],
        reasons_text(card), links_text(card), relation_text(card), card["study_no"], point_text(card),
        idea_scene_text(card) if idea else scene_note_text(fields.get("mainScene"), card.get("scene_note")),
    ]
    row += idea_cells(card)
    row += voice_cells(card, include_nickname)
    if marks:
        mark = card.get("mark") or {}
        row += [time_text(mark.get("marked_at")), mark.get("marker", ""), time_text(mark.get("exported_at"))]
    if include_nickname:
        row.append("、".join(card["nicknames"]))
    return row


def missing_required(headers: list[str], row: list[Any]) -> list[str]:
    """这一行缺了哪些必填列（允许为空的列见 OPTIONAL_COLUMNS）。"""
    return [h for h, v in zip(headers, row) if h not in OPTIONAL_COLUMNS and (v is None or v == "")]


def append_rows(card: dict[str, Any], include_nickname: bool) -> list[list[Any]]:
    rows = []
    for ref in card["relation_refs"]:
        row = [
            ref["id"], ref.get("title", ""), card["no"], card["fields"]["title"],
            "座舱 idea" if card.get("kind") == "idea" else card["polarity"],
            card["review_count"], card["owner_count"], vehicles_text(card), platforms_text(card), reasons_text(card),
            links_text(card), card["study_no"],
        ]
        if include_nickname:
            row.append("、".join(card["nicknames"]))
        rows.append(row)
    return rows


def main_headers(include_nickname: bool, marks: bool = False) -> list[str]:
    return (
        [h for h, _ in FEISHU_COLUMNS] + EXTRA_COLUMNS + IDEA_COLUMNS + VOICE_COLUMNS
        + (MARK_COLUMNS if marks else []) + ([NICKNAME_COLUMN] if include_nickname else [])
    )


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
    wide = {"用户故事": 60, "痛点/期望": 30, "需求洞察": 30, "功能逻辑": 30, "原因": 40, "证据链接": 48,
            "内容": 90, **{h: 56 for h in VOICE_COLUMNS}}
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
            "platforms": [{"name": p["name"], "owners": p["owners"]} for p in c["platforms"]],
            "reviewCount": c["review_count"],
            "ownerCount": c["owner_count"],
            "counterCount": c["counter_count"],
            "links": c["links"],
            "point": point_text(c),
            "sceneNote": scene_note_text(c["fields"].get("mainScene"), c.get("scene_note")),
        }
        voices = c.get("voices") or {}
        provenance["voices"] = [
            {"kind": kind, "text": voice_text(v, include_nickname)}
            for kind in ("support", "counter") for v in voices.get(kind) or []
        ]
        if include_nickname:
            provenance["nicknames"] = c["nicknames"]
        item["_provenance"] = provenance
        item["_relation"] = {"relation": c["relation"], "refs": c["relation_refs"]}
        if c.get("kind") == "idea":
            item["_idea"] = {
                "need": c.get("need") or "", "solutions": [s.get("text", "") for s in c.get("solutions") or []],
                "direction": c.get("agent_direction") or "", "evidence": EVIDENCE_LABELS.get(c.get("evidence_level") or "", ""),
                "draft": {k: (v or {}).get("text") for k, v in (c.get("draft") or {}).items()},
                "alsoScenes": c.get("also_scenes") or [],
            }
        out.append(item)
    return json.dumps(out, ensure_ascii=False, indent=2).encode("utf-8")


# ── 从数据库取导出用的卡片 ─────────────────────────────────────────────────────

async def load_cards(conn, study_id: int | list[int] | None, card_ids: list[int] | None) -> list[dict[str, Any]]:
    """study_id：一个研究、几个研究（合并查看），或不限（入库候选，此时必须给 card_ids）。按研究、卡号排。"""
    params: list[Any] = []
    where = "true"
    if study_id is not None:
        where = "c.study_id = ANY(%s)"
        params.append(study_id if isinstance(study_id, list) else [study_id])
    elif not card_ids:
        return []
    if card_ids:
        where += " AND c.id = ANY(%s)"
        params.append(card_ids)
    cur = await conn.execute(
        f"""
        SELECT c.id, c.card_no, c.polarity, c.relation, c.relation_refs, c.category,
               c.market, c.positioning, c.main_scene, c.sub_scene, c.main_role, c.main_seat,
               c.other_roles, c.other_seats, c.stage, c.story, c.pain, c.source, c.insight,
               c.value_theme, c.user_value, c.card_type, c.product_subcategory, c.product_family,
               c.feature_logic, c.title, c.review_count, c.owner_count, c.counter_count, st.short_id, c.point,
               c.scene_note, c.kind, c.need, c.solutions, coalesce(d.direction, c.agent_direction), c.evidence_level,
               c.also_scenes, c.draft
        FROM cards c JOIN studies st ON st.id = c.study_id
        LEFT JOIN idea_directions d ON d.study_id = c.study_id AND d.ident = c.ident
        WHERE {where} ORDER BY c.study_id, c.short_no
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
            "counter_count": r[28], "study_no": r[29], "point": r[30], "scene_note": r[31] or {},
            "vehicles": [], "platforms": [], "nodes": [], "links": [], "nicknames": [], "voices": {},
            "kind": r[32], "need": r[33], "solutions": r[34] or [], "agent_direction": r[35],
            "evidence_level": r[36], "also_scenes": r[37] or [], "draft": r[38] or {},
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
        "WHERE card_id = ANY(%s) AND node_key <> 'eval' ORDER BY card_id, sort_order",
        (ids,),
    )
    for card_id, key, role, label, text, owners in await cur.fetchall():
        cards[card_id]["nodes"].append({"key": key, "role": role, "label": label, "text": text, "owners": owners})
    cur = await conn.execute(
        """
        SELECT DISTINCT ON (ce.card_id, r.id) ce.card_id, r.platform, r.show_id, r.username, r.post_time, r.xhs_token
        FROM card_evidence ce JOIN reviews r ON r.id = ce.review_id
        WHERE ce.card_id = ANY(%s) AND ce.kind = 'support'
        ORDER BY ce.card_id, r.id
        """,
        (ids,),
    )
    per_card: dict[int, list[tuple]] = {}
    for card_id, platform, show_id, username, post_time, token in await cur.fetchall():
        per_card.setdefault(card_id, []).append((post_time, platform, show_id, username, token))
    for card_id, rows in per_card.items():
        rows.sort(key=lambda x: x[0] or date.min, reverse=True)  # 新的在前，没日期的最后
        cards[card_id]["links"] = [review_url(p, s, t) for _, p, s, _, t in rows]
        cards[card_id]["nicknames"] = sorted({u for _, _, _, u, _ in rows if u})
    for card_id, platforms in (await load_platform_owners(conn, ids)).items():
        cards[card_id]["platforms"] = platforms
    for card_id, voices in (await load_voices(conn, ids)).items():
        cards[card_id]["voices"] = voices
    return list(cards.values())


def idea_voice_fits(review: dict[str, Any]) -> bool:
    """座舱 idea 的一条口碑贴不贴题：说清了卡在哪，或者这条体验是不满 / 不及预期（夸的话不算）。"""
    return STUCK_KEY in review["keys"] or bool(review.get("pols", set()) & NEG_POLARITIES)


def _idea_rank(review: dict[str, Any]) -> tuple:
    return (
        STUCK_KEY not in review["keys"],
        not (review.get("pols", set()) & NEG_POLARITIES),
        STORY_LEVEL not in review.get("levels", set()),
        -len(set(review["keys"]) - {"eval"}),
        -(review["date"] or date.min).toordinal(),
        review["id"],
    )


def order_idea_reviews(reviews: list[dict[str, Any]], first: int | None = None) -> list[dict[str, Any]]:
    """座舱 idea 的口碑排序（v4.17，PLAN §7.7）：主线车主那条在前，除非它是夸的、又没说卡在哪——那就让给最贴的一条；
    其余贴题的在前（说清卡在哪 > 不满 > 故事级 > 命中环节多 > 新），不贴题的排最后。不按车型分散。"""
    ranked = sorted(reviews, key=_idea_rank)
    main = next((r for r in reviews if r["id"] == first), None)
    lead = main if main and idea_voice_fits(main) else next((r for r in ranked if idea_voice_fits(r)), main)
    rest = [r for r in ranked if r is not lead]
    head = [lead] if lead else []
    return head + [r for r in rest if idea_voice_fits(r)] + [r for r in rest if not idea_voice_fits(r)]


def pick_idea_voices(reviews: list[dict[str, Any]], n: int, first: int | None = None) -> list[dict[str, Any]]:
    """Idea 长条和导出的典型原声：排第一的那条 + 其余贴题的、不同车主的，最多 n 条；没有贴题的第二条就只给 1 条。"""
    ordered = order_idea_reviews(reviews, first)
    if not ordered:
        return []
    picked = [ordered[0]]
    for r in ordered[1:]:
        if len(picked) >= n:
            break
        if idea_voice_fits(r) and r["owner"] not in {p["owner"] for p in picked}:
            picked.append(r)
    return picked


def highlight_pieces(bodies: dict[int, str], hits: list[dict[str, Any]], bridge: int = BRIDGE_CHARS) -> list[str]:
    """一条口碑里命中的部分，按原文顺序（v4.17 长条原声）：重叠的合并；同一分段里只隔 bridge 个字以内的连起来，
    中间的字照原文带上；每一段都是分段正文的逐字子串。"""
    spans = sorted((h["seq"], h["start"], h["end"]) for h in hits if h["end"] > h["start"])
    merged: list[list[int]] = []
    for seq, start, end in spans:
        if merged and merged[-1][0] == seq and start <= merged[-1][2] + bridge:
            merged[-1][2] = max(merged[-1][2], end)
        else:
            merged.append([seq, start, end])
    pieces = []
    for seq, start, end in merged:
        text = (bodies.get(seq) or "")[start:end].strip()
        if text:
            pieces.append(text)
    return pieces


def pick_voices(reviews: list[dict[str, Any]], kind: str, n: int | None = None,
                first: int | None = None) -> list[dict[str, Any]]:
    """从一张卡的口碑里挑典型原声。reviews：[{id, keys, date, owner, vehicle, points}]（points 可以没有）。

    排序同详情页原文区：一条口碑里命中这张卡的环节多的在前，其次日期新的。支持的取 2 条、反向的取 1 条
    （n 给了就按同样的规则接着往下挑，详情页「再看 3 条」用）。从第二条起必须是没出现过的车主；支持的另外
    优先没出现过的要点（场景卡包含几个要点时，v4.14），其次没出现过的车款。
    first：排第一的口碑（座舱 idea 的主线车主那条，v4.15）。"""
    ranked = sorted(reviews, key=lambda r: (r["id"] != first, -len(r["keys"]), -(r["date"] or date.min).toordinal(),
                                            r["id"]))
    if not ranked:
        return []
    want = n if n is not None else (1 if kind == "counter" else 2)
    picked = [ranked[0]]
    while len(picked) < want:
        owners = {r["owner"] for r in picked}
        rest = [r for r in ranked if r["owner"] not in owners]
        if not rest:
            break
        if kind == "counter":
            picked.append(rest[0])
            continue
        seen_points: set[str] = set().union(*(r.get("points") or set() for r in picked))
        vehicles = {r["vehicle"] for r in picked}
        new_point = lambda r: bool(r.get("points")) and not set(r["points"]) <= seen_points  # noqa: E731
        new_vehicle = lambda r: r["vehicle"] not in vehicles  # noqa: E731
        picked.append(
            next((r for r in rest if new_point(r) and new_vehicle(r)), None)
            or next((r for r in rest if new_point(r)), None)
            or next((r for r in rest if new_vehicle(r)), None)
            or rest[0]
        )
    return picked


async def load_voices(
    conn, card_ids: list[int], support: int = 2, counter: int = 1, evaluation: int = 0,
) -> dict[int, dict[str, list[dict[str, Any]]]]:
    """每张卡的典型原声：{card_id: {"support": [最多 support 条], "counter": [最多 counter 条]}}。
    导出用 2 + 1；详情页的「用户原声」多取几条供「再看」，前 2 + 1 条和导出的一样。

    片段是分段正文的逐字子串：取这条口碑里优先级最高的命中环节所在的分段，以该分段第一处命中为中心截取。
    marks 是片段里命中处的 UTF-16 位置（详情页高亮用）；keys 是这条口碑命中这张卡的哪几个环节。"""
    cur = await conn.execute(
        """
        SELECT ce.card_id, ce.kind, ce.review_id, ce.node_key, en.role, en.section_seq, en.start_pos, en.end_pos,
               s.name, r.spec_name, r.post_time, r.username, r.platform, r.show_id,
               coalesce(r.author_id, r.username, 'review:' || r.id), r.xhs_token, r.title, e.point, e.polarity, e.level
        FROM card_evidence ce
        JOIN experience_nodes en ON en.id = ce.experience_node_id
        JOIN experiences e ON e.id = en.experience_id
        JOIN reviews r ON r.id = ce.review_id
        JOIN series s ON s.id = r.series_id
        WHERE ce.card_id = ANY(%s)
        """,
        (card_ids,),
    )
    groups: dict[tuple[int, str], dict[int, dict[str, Any]]] = defaultdict(dict)
    for (card_id, kind, review_id, key, role, seq, start, end,
         vehicle, spec, posted, username, platform, show_id, owner, token, title, point, polarity, level) in await cur.fetchall():
        review = groups[(card_id, kind)].setdefault(review_id, {
            "id": review_id, "keys": set(), "hits": [], "date": posted, "owner": owner, "vehicle": vehicle,
            "spec": spec or "", "nickname": username or "", "url": review_url(platform, show_id, token),
            "platform": platform, "title": title or "", "points": set(), "pols": set(), "levels": set(),
        })
        review["keys"].add(key)
        if polarity:
            review["pols"].add(polarity)
        if level:
            review["levels"].add(level)
        review["hits"].append({"key": key, "role": role, "seq": seq, "start": start, "end": end})
        if point and kind == "support":
            review["points"].add(point)

    # 座舱 idea（v4.15）：主线车主那条口碑排第一
    cur = await conn.execute(
        "SELECT id, main_review_id FROM cards WHERE id = ANY(%s) AND kind = 'idea'", (card_ids,),
    )
    first = dict(await cur.fetchall())
    want = {"support": support, "counter": counter, "evaluation": evaluation}
    picked: list[tuple[int, str, dict[str, Any], dict[str, Any]]] = []
    for (card_id, kind), reviews in groups.items():
        if not want.get(kind):
            continue
        if kind == "support" and card_id in first:
            chosen = pick_idea_voices(list(reviews.values()), want[kind], first[card_id])
        else:
            chosen = pick_voices(list(reviews.values()), kind, want[kind], first.get(card_id) if kind == "support" else None)
        for review in chosen:
            focus = min(review["hits"], key=lambda h: (ROLE_PRIORITY.get(h["role"], 9), h["seq"], h["start"]))
            picked.append((card_id, kind, review, focus))
    if not picked:
        return {}
    cur = await conn.execute(
        "SELECT review_id, seq, name, score, body FROM review_sections WHERE review_id = ANY(%s)",
        (sorted({review["id"] for _, _, review, _ in picked}),),
    )
    sections = {(r[0], r[1]): (r[2], r[3], r[4]) for r in await cur.fetchall()}
    out: dict[int, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: {"support": [], "counter": [], "evaluation": []})
    for card_id, kind, review, focus in picked:
        name, score, body = sections.get((review["id"], focus["seq"]), ("", None, ""))
        spans = [(h["start"], h["end"], h["key"]) for h in review["hits"] if h["seq"] == focus["seq"]]
        snip = snippet(body, spans, VOICE_CONTEXT)
        if not snip["text"]:
            continue
        role_of = {h["key"]: h["role"] for h in review["hits"]}
        bodies = {seq: sections.get((review["id"], seq), ("", None, ""))[2] for seq in {h["seq"] for h in review["hits"]}}
        out[card_id][kind].append({
            # 只铺高亮的部分（v4.17 Idea 长条）
            "pieces": highlight_pieces(bodies, review["hits"]),
            "review_id": review["id"], "seq": focus["seq"], "text": snip["text"], "lead": snip["lead"],
            "tail": snip["tail"], "marks": [{**m, "role": role_of.get(m["key"], "")} for m in snip["marks"]],
            "keys": sorted(review["keys"]), "section": name, "score": score,
            "vehicle": review["vehicle"], "spec": review["spec"],
            "date": review["date"].strftime("%Y-%m") if review["date"] else "",
            "nickname": review["nickname"], "url": review["url"], "platform": review["platform"],
            "title": review["title"],
        })
    return dict(out)
