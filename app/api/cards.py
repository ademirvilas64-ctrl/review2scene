"""场景卡详情、指向它的口碑（证据）列表、本卡证据 CSV（PLAN §7.4–§7.6）。

所有引文位置在这里从 Python 字符下标换算成 UTF-16 下标再输出（PLAN §7.1）。

v4.15：座舱 idea 和场景卡同表（kind = idea），详情另带用户需求、解法、草稿 7 栏、3.0 方向（用户改过的优先）、
口碑原文和也支持这一点的评价走证据列表（v4.17 抽屉一页铺开，主线车主在前、按贴题程度排）；可以改 3.0 方向（按 idea 身份记，重算后不丢）。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any
from urllib.parse import quote as urlquote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.common import PLATFORM_NAMES, mask_nickname, resolve_card, short_label
from app.db import aconnect
from app.export import load_platform_owners, load_voices, order_idea_reviews, review_url, to_csv
from app.scenes import basis_label, group_scene, no_scene, scene_text
from app.marks import card_kind
from app.stages.quotes import ROLE_PRIORITY, Utf16Index, snippet
from app.taxonomy import AGENT_DIRECTIONS, FIELD_NAMES, UNDECIDED_DIRECTION, domain_of, scene_label

router = APIRouter()

ROLES = ("情境", "触点", "体验", "原因", "影响", "对照", "应对")
PAGE_SIZE = 50
VOICES_SUPPORT, VOICES_COUNTER = 5, 3  # 用户原声：默认露出 2 + 1 条，「再看」再多 3 + 2 条
DRAFT_LABELS = {"who": "谁", "when": "什么时候", "stuck": "卡在哪", "cope": "怎么变通", "pain": "痛点",
                "expect": "期望的结果", "after": "解决后的样子"}


@router.get("/{key}")
async def card_detail(key: str) -> dict[str, Any]:
    async with await aconnect() as conn:
        ref = await resolve_card(conn, key)
        cur = await conn.execute(
            """
            SELECT c.card_no, c.short_no, c.study_id, st.short_id, c.theme, c.polarity, c.direction, c.aspect,
                   c.market, c.positioning, c.main_scene, c.sub_scene, c.stage, c.main_role, c.main_seat,
                   c.other_roles, c.other_seats, c.story, c.pain, c.insight, c.feature_logic, c.title, c.source,
                   c.value_theme, c.user_value, c.card_type, c.product_subcategory, c.product_family, c.category,
                   c.relation, c.relation_refs, c.review_count, c.owner_count, c.counter_count, c.no_scene_count,
                   c.first_post, c.last_post, c.issues, c.point, c.point_owner_count, c.scene_note,
                   c.kind, c.need, c.solutions, coalesce(d.direction, c.agent_direction), c.evidence_level,
                   c.also_scenes, c.main_review_id, c.eval_count, c.draft, d.direction IS NOT NULL
            FROM cards c JOIN studies st ON st.id = c.study_id
            LEFT JOIN idea_directions d ON d.study_id = c.study_id AND d.ident = c.ident
            WHERE c.id=%s
            """,
            (ref["id"],),
        )
        r = await cur.fetchone()
        cur = await conn.execute(
            "SELECT node_key, role, label, text, owner_count, review_count FROM card_nodes "
            "WHERE card_id=%s ORDER BY sort_order",
            (ref["id"],),
        )
        nodes = [
            {"key": k, "role": role, "label": label, "text": text, "owners": owners, "reviews": reviews,
             "solo": owners == 1, "derived": role == "洞察"}
            for k, role, label, text, owners, reviews in await cur.fetchall()
        ]
        cur = await conn.execute(
            "SELECT cv.series_id, s.name, cv.review_count, cv.owner_count FROM card_vehicles cv "
            "JOIN series s ON s.id = cv.series_id WHERE cv.card_id=%s ORDER BY cv.review_count DESC, s.name",
            (ref["id"],),
        )
        vehicles = [{"series_id": a, "name": b, "reviews": c, "owners": d} for a, b, c, d in await cur.fetchall()]
        sources = (await load_platform_owners(conn, [ref["id"]])).get(ref["id"], [])
        cur = await conn.execute(
            "SELECT para_no, node_keys FROM story_refs WHERE card_id=%s ORDER BY para_no", (ref["id"],),
        )
        para_refs = {p: keys for p, keys in await cur.fetchall()}
        cur = await conn.execute(
            "SELECT card_no, short_no, title FROM cards WHERE study_id=%s ORDER BY short_no", (ref["study_id"],),
        )
        siblings = await cur.fetchall()
        # 相关的卡（同一主题、同一方向）：
        # - 通用卡：同一要点的其他场景版本（v4.10 前），以及包含这个要点的场景卡（v4.11）；
        # - 场景卡（v4.11）：同一主题在其他场景的场景卡
        cur = await conn.execute(
            """
            SELECT o.card_no, o.short_no, o.title, o.main_scene, o.sub_scene, o.stage, o.owner_count
            FROM cards c JOIN cards o ON o.study_id = c.study_id AND o.theme = c.theme
                                     AND o.direction = c.direction AND o.id <> c.id
            WHERE c.id = %s AND (
                o.point = c.point
                OR o.scene_note->'points' @> jsonb_build_array(jsonb_build_object('point', c.point))
                OR (c.scene_note ? 'points' AND o.scene_note ? 'points'))
            ORDER BY o.owner_count DESC, o.short_no
            """,
            (ref["id"],),
        )
        versions = [
            {"no": a, "short": short_label(b), "title": t, "scene": scene_text(m, sub, st), "owners": n}
            for a, b, t, m, sub, st, n in await cur.fetchall()
        ]
        is_idea = r[41] == "idea"
        # 用户原声（v4.14）：和导出的典型原声同一套挑法，多取几条给「再看」
        # 座舱 idea（v4.17）：抽屉里的口碑原文、评价都走证据列表（/evidence），这里不再取
        voices = {} if is_idea else (await load_voices(
            conn, [ref["id"]], support=VOICES_SUPPORT, counter=VOICES_COUNTER,
        )).get(ref["id"], {})

    (card_no, short_no, study_id, study_short, theme, polarity, direction, aspect, market, positioning, main_scene,
     sub_scene, stage, main_role, main_seat, other_roles, other_seats, story, pain, insight, feature_logic, title,
     source, value_theme, user_value, card_type, subcat, family, category, relation, relation_refs, review_count,
     owner_count, counter_count, no_scene_count, first_post, last_post, issues, point, point_owners, scene_note,
     kind, need, solutions, agent_direction, evidence_level, also_scenes, main_review_id, eval_count, draft,
     direction_changed) = r

    blocks = [b.strip() for b in (story or "").split("\n\n") if b.strip()]
    body = blocks[1:] if blocks and blocks[0].startswith("[") else blocks
    paragraphs = [
        {"no": i, "text": text, "refs": para_refs.get(i, []), "derived": not para_refs.get(i)}
        for i, text in enumerate(body)
    ]
    fields = {
        "id": card_no, "row": "", "market": market, "positioning": positioning, "mainScene": main_scene,
        "subScene": sub_scene, "mainRole": main_role, "mainSeat": main_seat, "otherRoles": other_roles,
        "otherSeats": other_seats, "stage": stage, "story": story, "pain": pain, "source": source,
        "insight": insight, "valueTheme": value_theme, "userValue": user_value, "type": card_type,
        "productSubcategory": subcat, "productFamily": family, "featureLogic": feature_logic,
        "productType": "", "computePlatform": "", "title": title, "storyboard": "", "oldTag": "",
    }
    index = next(i for i, s in enumerate(siblings) if s[0] == card_no)
    neighbor = lambda s: {"no": s[0], "short": short_label(s[1]), "title": s[2]}  # noqa: E731
    return {
        "id": ref["id"], "no": card_no, "short": short_label(short_no), "short_no": short_no,
        "study": {"id": study_id, "short_id": study_short},
        "theme": theme, "polarity": polarity, "direction": direction, "aspect": aspect,
        "point": point, "point_owners": point_owners, "versions": versions,
        # 卡的种类：idea 座舱 idea（v4.15）| scene 场景卡（主题 × 场景，v4.11）| general 通用卡
        # | legacy v4.10 前按要点拆场景版本的卡
        "kind": "idea" if is_idea else card_kind(main_scene, point, scene_note),
        "scene_points": (scene_note or {}).get("points") or [],
        "scene": group_scene(main_scene), "no_scene": no_scene(main_scene, scene_note, owner_count),
        "scene_note": _scene_note(scene_note or {}),
        "domain": domain_of(group_scene(main_scene)), "main_scene_label": scene_label(main_scene),
        "fields": {k: fields[k] for k in FIELD_NAMES}, "category": category,
        "story": {"title": title, "paragraphs": paragraphs},
        "nodes": nodes,
        "missing_roles": [role for role in ROLES if not any(n["role"] == role for n in nodes)],
        "vehicles": vehicles,
        "sources": sources,  # 来源构成（v4.13）：汽车之家几位、小红书几位
        "review_count": review_count, "owner_count": owner_count, "counter_count": counter_count,
        "no_scene_count": no_scene_count,
        "first_post": first_post, "last_post": last_post,
        "relation": relation, "relation_refs": relation_refs or [],
        "issues": issues or [],
        "voices": {k: [_voice(v, nodes) for v in voices.get(k, [])] for k in ("support", "counter", "evaluation")},
        "idea": _idea(need, solutions, agent_direction, direction_changed, evidence_level, also_scenes, main_review_id,
                      eval_count, draft) if is_idea else None,
        "prev": neighbor(siblings[index - 1]) if index > 0 else None,
        "next": neighbor(siblings[index + 1]) if index + 1 < len(siblings) else None,
    }


def _idea(need: str | None, solutions: list | None, direction: str | None, changed: bool, evidence: str | None,
          also: list | None, main_review_id: int | None, eval_count: int, draft: dict | None) -> dict[str, Any]:
    """座舱 idea 的部分：用户需求、解法、3.0 方向、证据、也出现在的场景、草稿 7 栏（原话的那几栏带主线车主的口碑 id）。"""
    rows = []
    for key, label in DRAFT_LABELS.items():
        cell = (draft or {}).get(key) or {}
        rows.append({
            "key": key, "label": label, "text": cell.get("text") or "", "source": cell.get("source") or "",
            "review_id": main_review_id if cell.get("source") == "原话" else None,
        })
    return {
        "need": need or "", "solutions": [s.get("text", "") for s in solutions or [] if s.get("text")],
        "direction": direction or UNDECIDED_DIRECTION, "direction_changed": changed,
        "directions": [*AGENT_DIRECTIONS, UNDECIDED_DIRECTION],
        "evidence": evidence or "clue", "also_scenes": also or [], "main_review_id": main_review_id,
        "eval_count": eval_count, "draft": rows,
    }


def _voice(v: dict[str, Any], nodes: list[dict[str, Any]]) -> dict[str, Any]:
    """详情页的一条用户原声：逐字片段、命中处（UTF-16）、命中这张卡的哪几个环节、出处。不带昵称。"""
    labels = {n["key"]: n for n in nodes}
    order = [n["key"] for n in nodes]
    label = lambda k: "反向" if k == "counter" else labels.get(k, {}).get("label", k)  # noqa: E731
    return {
        "review_id": v["review_id"], "text": v["text"], "lead": v["lead"], "tail": v["tail"],
        # 同一句被几个节点引用时（反向声音都叫 counter），起止相同的只留一个
        "marks": [
            {**m, "label": label(m["key"])}
            for i, m in enumerate(v["marks"])
            if (m["start"], m["end"], m["key"]) not in {(x["start"], x["end"], x["key"]) for x in v["marks"][:i]}
        ],
        "hits": [
            {"key": k, "role": labels.get(k, {}).get("role", ""), "label": label(k)}
            for k in sorted(v["keys"], key=lambda k: order.index(k) if k in order else 99) if k != "counter"
        ],
        "section": v["section"], "score": v["score"], "vehicle": v["vehicle"], "spec": v["spec"] or None,
        "date": v["date"] or None, "platform": PLATFORM_NAMES.get(v["platform"], v["platform"]),
        "platform_key": v["platform"], "title": v["title"] or None, "url": v["url"],
    }


def _scene_note(note: dict[str, Any]) -> dict[str, Any]:
    """场景说明：依据（原文句子或购车用途，各几位车主）；通用卡另有没说明场景的、特殊情形的车主数和零散场景。
    v4.10 前"场景未说明"的卡只有 no_scene 和 scattered（零散场景是场景单元）。"""
    if not note:
        return {}
    out: dict[str, Any] = {k: note[k] for k in ("no_scene", "general", "stated") if k in note}
    out["scattered"] = [
        {"scene": scene_text(s.get("main"), s.get("sub"), s.get("stage")), "owners": s.get("owners", 0)}
        for s in note.get("scattered") or []
    ]
    out["basis"] = [
        {"kind": b.get("kind", "text"), "label": basis_label(b), "review": b.get("review"), "owners": b.get("owners", 0)}
        for b in note.get("basis") or []
    ]
    return out


async def _node_labels(conn, card_id: int) -> dict[str, dict[str, str]]:
    cur = await conn.execute(
        "SELECT node_key, role, label FROM card_nodes WHERE card_id=%s ORDER BY sort_order", (card_id,),
    )
    labels = {k: {"role": role, "label": label} for k, role, label in await cur.fetchall()}
    labels["counter"] = {"role": "反向", "label": "反向声音"}
    return labels


@router.get("/{key}/evidence")
async def card_evidence(
    key: str,
    view: str = Query("support", pattern="^(support|counter|evaluation)$"),
    node: str | None = None,
    vehicle: list[int] = Query(default=[]),
    cursor: int = 0,
    limit: int = PAGE_SIZE,
) -> dict[str, Any]:
    limit = max(1, min(limit, 200))
    async with await aconnect() as conn:
        ref = await resolve_card(conn, key)
        labels = await _node_labels(conn, ref["id"])
        cur = await conn.execute("SELECT kind, main_review_id FROM cards WHERE id=%s", (ref["id"],))
        card_kind_, main_review = await cur.fetchone()
        is_idea = card_kind_ == "idea"
        cur = await conn.execute(
            """
            SELECT ce.review_id, ce.node_key, en.role, en.section_seq, en.start_pos, en.end_pos, r.series_id, s.name,
                   e.polarity, e.level, coalesce(r.author_id, r.username, 'review:' || r.id)
            FROM card_evidence ce
            JOIN experience_nodes en ON en.id = ce.experience_node_id
            JOIN experiences e ON e.id = en.experience_id
            JOIN reviews r ON r.id = ce.review_id
            JOIN series s ON s.id = r.series_id
            WHERE ce.card_id=%s AND ce.kind=%s
            """,
            (ref["id"], view),
        )
        hits: dict[int, list[dict[str, Any]]] = defaultdict(list)
        series_of: dict[int, tuple[int, str]] = {}
        traits: dict[int, dict[str, Any]] = {}
        for (review_id, node_key, role, seq, start, end, series_id, series_name, polarity, level,
             owner) in await cur.fetchall():
            hits[review_id].append({"key": node_key, "role": role, "seq": seq, "start": start, "end": end})
            series_of[review_id] = (series_id, series_name)
            t = traits.setdefault(review_id, {"pols": set(), "levels": set(), "owner": owner})
            if polarity:
                t["pols"].add(polarity)
            if level:
                t["levels"].add(level)

        # 筛选条上的计数：本页签全部口碑按节点、按车型
        node_facet: dict[str, set[int]] = defaultdict(set)
        vehicle_facet: dict[tuple[int, str], set[int]] = defaultdict(set)
        for review_id, hs in hits.items():
            for h in hs:
                node_facet[h["key"]].add(review_id)
            vehicle_facet[series_of[review_id]].add(review_id)

        selected = [
            rid for rid, hs in hits.items()
            if (not node or any(h["key"] == node for h in hs)) and (not vehicle or series_of[rid][0] in vehicle)
        ]
        cur = await conn.execute(
            "SELECT id, post_time FROM reviews WHERE id = ANY(%s)", (selected,),
        )
        post_time = {rid: t for rid, t in await cur.fetchall()}
        if is_idea:
            # 座舱 idea（v4.17）：主线车主在前，其余按贴题程度排，和 Idea 长条上露的两条同一套规则
            ordered = order_idea_reviews(
                [{"id": rid, "keys": {h["key"] for h in hits[rid]}, "date": post_time.get(rid), **traits[rid]}
                 for rid in selected],
                main_review if view == "support" else None,
            )
            selected = [r["id"] for r in ordered]
        else:
            selected.sort(key=lambda rid: (-len({h["key"] for h in hits[rid]}), -(post_time.get(rid) or date.min).toordinal(), rid))
        page = selected[cursor: cursor + limit]

        cur = await conn.execute(
            "SELECT id, spec_name, post_time, username, platform, show_id, xhs_token, title FROM reviews "
            "WHERE id = ANY(%s)",
            (page,),
        )
        meta = {r[0]: r[1:] for r in await cur.fetchall()}
        cur = await conn.execute(
            "SELECT review_id, seq, name, score, body FROM review_sections WHERE review_id = ANY(%s)", (page,),
        )
        sections = {(r[0], r[1]): {"name": r[2], "score": r[3], "body": r[4]} for r in await cur.fetchall()}
        also: dict[int, list[dict[str, Any]]] = defaultdict(list)
        if is_idea and page:
            cur = await conn.execute(
                """
                SELECT DISTINCT ce.review_id, c.card_no, c.short_no, c.title FROM card_evidence ce
                JOIN cards c ON c.id = ce.card_id
                WHERE ce.review_id = ANY(%s) AND ce.kind = 'support' AND c.study_id = %s AND c.id <> %s
                ORDER BY ce.review_id, c.short_no
                """,
                (page, ref["study_id"], ref["id"]),
            )
            for rid, no, sn, title in await cur.fetchall():
                also[rid].append({"no": no, "short": short_label(sn), "title": title})

    items = []
    for rid in page:
        hs = [h for h in hits[rid] if not node or h["key"] == node]
        focus = min(hs, key=lambda h: (ROLE_PRIORITY.get(h["role"], 9), h["seq"], h["start"]))
        sec = sections.get((rid, focus["seq"]), {"name": "", "score": None, "body": ""})
        snip = snippet(sec["body"], [(h["start"], h["end"], h["key"]) for h in hs if h["seq"] == focus["seq"]])
        role_of = {h["key"]: h["role"] for h in hs}
        for m in snip["marks"]:
            m["role"] = role_of.get(m["key"], "")
            m["label"] = labels.get(m["key"], {}).get("label", "")
        spec, posted, username, platform, show_id, xhs_token, note_title = meta[rid]
        keys = sorted({h["key"] for h in hits[rid]}, key=lambda k: list(labels).index(k) if k in labels else 99)
        items.append({
            "review_id": rid,
            "vehicle": series_of[rid][1], "series_id": series_of[rid][0],
            "spec": spec, "date": posted, "nickname": mask_nickname(username),
            "platform": PLATFORM_NAMES.get(platform, platform), "platform_key": platform,
            "url": review_url(platform, show_id, xhs_token), "title": note_title,
            "hit_count": len(hits[rid]),
            "hits": [{"key": k, **labels.get(k, {"role": "", "label": k})} for k in keys],
            "snippet": {"section": sec["name"], "score": sec["score"], **snip},
        })
        if is_idea:
            # 抽屉里一条口碑一个横条（v4.17）：命中的分段整段给出，高亮位置按 UTF-16
            items[-1].update({
                "main": view == "support" and rid == main_review,
                "sections": _hit_sections(hits[rid], sections, rid, labels),
                "also": also.get(rid, []),
            })
    return {
        "view": view,
        "total": len(selected),
        "items": items,
        "next_cursor": cursor + limit if cursor + limit < len(selected) else None,
        "facets": {
            "nodes": [
                {"key": k, **labels.get(k, {"role": "", "label": k}), "reviews": len(v)}
                for k, v in sorted(node_facet.items(), key=lambda kv: list(labels).index(kv[0]) if kv[0] in labels else 99)
            ],
            "vehicles": [
                {"series_id": sid, "name": name, "reviews": len(v)}
                for (sid, name), v in sorted(vehicle_facet.items(), key=lambda kv: -len(kv[1]))
            ],
        },
    }


def _hit_sections(review_hits: list[dict[str, Any]], sections: dict[tuple[int, int], dict[str, Any]], rid: int,
                  labels: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    out = []
    for seq in sorted({h["seq"] for h in review_hits}):
        sec = sections.get((rid, seq))
        if not sec or not sec["body"]:
            continue
        to16 = Utf16Index(sec["body"])
        marks = [
            {"start": to16(h["start"]), "end": to16(h["end"]), "key": h["key"], "role": h["role"],
             "label": labels.get(h["key"], {}).get("label", "")}
            for h in sorted(review_hits, key=lambda h: (h["start"], -h["end"])) if h["seq"] == seq and h["end"] > h["start"]
        ]
        out.append({"seq": seq, "name": sec["name"], "score": sec["score"], "text": sec["body"], "marks": marks})
    return out


@router.get("/{key}/evidence.csv")
async def card_evidence_csv(key: str, nickname: bool = False) -> Response:
    async with await aconnect() as conn:
        ref = await resolve_card(conn, key)
        cur = await conn.execute(
            """
            SELECT ce.kind, ce.node_key, cn.label, cn.text, en.role, s.name, r.spec_name, r.post_time,
                   rs.name, en.quote, r.platform, r.show_id, r.username, cn.sort_order, r.xhs_token
            FROM card_evidence ce
            JOIN experience_nodes en ON en.id = ce.experience_node_id
            JOIN reviews r ON r.id = ce.review_id
            JOIN series s ON s.id = r.series_id
            LEFT JOIN card_nodes cn ON cn.card_id = ce.card_id AND cn.node_key = ce.node_key
            LEFT JOIN review_sections rs ON rs.review_id = r.id AND rs.seq = en.section_seq
            WHERE ce.card_id=%s
            ORDER BY ce.kind DESC, cn.sort_order NULLS LAST, r.post_time DESC NULLS LAST, r.id
            """,
            (ref["id"],),
        )
        rows = await cur.fetchall()
    headers = ["卡片编号", "种类", "拆招节点", "节点结论", "车型", "款型", "发布时间", "分段", "引文", "来源平台", "原文链接"]
    if nickname:
        headers.append("车主昵称")
    out = []
    for (kind, _key, label, text, role, series, spec, posted, section, quote, platform, show_id, username, _,
         token) in rows:
        row = [
            ref["no"], "支撑" if kind == "support" else "反向声音",
            label if kind == "support" else f"反向（{role}）", text if kind == "support" else "",
            series, spec or "", str(posted or ""), section or "", quote, PLATFORM_NAMES.get(platform, platform),
            review_url(platform, show_id, token),
        ]
        if nickname:
            row.append(username or "")
        out.append(row)
    filename = f"{ref['no']}_证据.csv"
    return Response(
        content=to_csv(headers, out), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=\"evidence.csv\"; filename*=UTF-8''{urlquote(filename)}"},
    )


class DirectionIn(BaseModel):
    direction: str = Field(min_length=1, max_length=20)
    by: str = Field(default="", max_length=80)


@router.post("/{key}/direction")
async def set_direction(key: str, body: DirectionIn) -> dict[str, Any]:
    """改座舱 idea 的 3.0 方向（v4.15）：谁都能改，按「研究 + idea 身份」记，重算后照样生效。"""
    if body.direction not in (*AGENT_DIRECTIONS, UNDECIDED_DIRECTION):
        raise HTTPException(400, "方向只能从 3.0 的 8 个方向里选，或者「待定」")
    async with await aconnect() as conn:
        ref = await resolve_card(conn, key)
        cur = await conn.execute("SELECT kind, ident, agent_direction FROM cards WHERE id=%s", (ref["id"],))
        kind, ident, original = await cur.fetchone()
        if kind != "idea":
            raise HTTPException(400, "只有座舱 idea 有 3.0 方向")
        if body.direction == original:
            await conn.execute("DELETE FROM idea_directions WHERE study_id=%s AND ident=%s", (ref["study_id"], ident))
        else:
            await conn.execute(
                "INSERT INTO idea_directions (study_id, ident, direction, changed_by) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (study_id, ident) DO UPDATE SET direction=EXCLUDED.direction, "
                "changed_by=EXCLUDED.changed_by, changed_at=now()",
                (ref["study_id"], ident, body.direction, body.by.strip()),
            )
    return {"direction": body.direction, "changed": body.direction != original}
