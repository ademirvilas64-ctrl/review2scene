"""主题总览（PLAN §7.8，v4.8）：车主最常聊什么、哪里骂得最多、哪些出了卡。

- 列表：每个主题的提及车主（占范围内有体验的车主的比例）、正负车主、说明了场景的比例、要点数、达到门槛的要点数、卡数。
- 单个主题：每个要点的正负车主数和代表原话、对应的卡；场景分布（v4.10 起按用车场景）。
- 按需求类别汇总（v4.10）：每个价值主题的卡数（正向 / 负向）、覆盖车主、主要来自哪些主题。
车主数按 PLAN §7.1 去重（汽车之家用户 ID，没有时按昵称）。要点归并之前的老研究没有要点，按说法算。
v4.15：不属于座舱里的事的体验（范围外）不算进来；出 idea 的研究里主题总览只作背景。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.api.common import short_label
from app.db import aconnect
from app.llm.config import load as load_settings
from app.stages.cards import owner_threshold
from app.scenes import scene_text
from app.stages.points import CATEGORIES, OTHER_CATEGORY
from app.taxonomy import OTHER_VALUE_THEME, domain_of

router = APIRouter()

OWNER = "coalesce(r.author_id, r.username, 'review:' || r.id)"
POINT = "coalesce(e.point, e.aspect, e.touchpoint)"
# 卡的需求类别；v4.10 前个别卡填了两个价值主题，按第一个算
NEED = "split_part(coalesce(nullif(c.value_theme, ''), '未填'), ',', 1)"
UNFILLED = "未填"


async def _study(conn, study_id: int) -> dict[str, Any]:
    cur = await conn.execute(
        "SELECT id, short_id, status, stage_notes, card_count FROM studies WHERE id=%s", (study_id,),
    )
    row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "研究不存在")
    return {"id": row[0], "short_id": row[1], "status": row[2], "notes": row[3] or {}, "card_count": row[4]}


async def _threshold(notes: dict[str, Any], total_owners: int) -> int:
    """写卡时用的门槛；还没写卡时按要点归并时的门槛，都没有就按当前设置算。"""
    for stage in ("write_card", "points"):
        value = (notes.get(stage) or {}).get("threshold")
        if isinstance(value, int):
            return value
    settings = await load_settings()
    return owner_threshold(total_owners, settings.params)


@router.get("/{study_id}/themes")
async def theme_overview(study_id: int) -> dict[str, Any]:
    async with await aconnect() as conn:
        study = await _study(conn, study_id)
        cur = await conn.execute(
            f"""
            SELECT count(*), count(DISTINCT e.review_id), count(DISTINCT {OWNER})
            FROM experiences e JOIN reviews r ON r.id = e.review_id
            WHERE e.study_id = %s AND e.theme IS NOT NULL AND e.in_scope IS NOT FALSE
            """,
            (study_id,),
        )
        total_exps, total_reviews, total_owners = await cur.fetchone()
        threshold = await _threshold(study["notes"], total_owners)

        cur = await conn.execute(
            f"""
            SELECT e.theme,
                   count(*),
                   count(DISTINCT {OWNER}),
                   count(DISTINCT {OWNER}) FILTER (WHERE e.direction = '正向'),
                   count(DISTINCT {OWNER}) FILTER (WHERE e.direction = '负向'),
                   count(*) FILTER (WHERE e.direction = '负向'),
                   count(*) FILTER (WHERE e.main_scene IS NOT NULL),
                   count(DISTINCT {POINT})
            FROM experiences e JOIN reviews r ON r.id = e.review_id
            WHERE e.study_id = %s AND e.theme IS NOT NULL AND e.in_scope IS NOT FALSE
            GROUP BY e.theme
            """,
            (study_id,),
        )
        rows = await cur.fetchall()
        cur = await conn.execute(
            f"""
            SELECT theme, count(*) FROM (
                SELECT e.theme FROM experiences e JOIN reviews r ON r.id = e.review_id
                WHERE e.study_id = %s AND e.theme IS NOT NULL AND e.in_scope IS NOT FALSE
                GROUP BY e.theme, {POINT}, e.direction
                HAVING count(DISTINCT {OWNER}) >= %s
            ) g GROUP BY theme
            """,
            (study_id, threshold),
        )
        passing = dict(await cur.fetchall())
        cur = await conn.execute("SELECT theme, count(*) FROM cards WHERE study_id=%s GROUP BY theme", (study_id,))
        cards = dict(await cur.fetchall())
        cur = await conn.execute("SELECT theme, category FROM study_themes WHERE study_id=%s", (study_id,))
        categories = dict(await cur.fetchall())
        needs = await _needs(conn, study_id, total_owners)

    themes = []
    for theme, exps, owners, pos, neg, neg_exps, with_scene, points in rows:
        themes.append({
            "theme": theme,
            "category": categories.get(theme, OTHER_CATEGORY),
            "experiences": exps,
            "owners": owners,
            "share": round(owners / total_owners, 4) if total_owners else 0,
            "pos_owners": pos,
            "neg_owners": neg,
            "neg_experiences": neg_exps,
            "scene_rate": round(with_scene / exps, 4) if exps else 0,
            "points": points,
            "passing_points": passing.get(theme, 0),
            "cards": cards.get(theme, 0),
        })
    themes.sort(key=lambda t: (-t["owners"], t["theme"]))
    present = {t["category"] for t in themes}
    return {
        "study": {k: study[k] for k in ("id", "short_id", "status", "card_count")},
        "totals": {"experiences": total_exps, "reviews": total_reviews, "owners": total_owners,
                   "themes": len(themes), "threshold": threshold},
        "categories": [c for c in (*CATEGORIES, OTHER_CATEGORY) if c in present],
        "themes": themes,
        "needs": needs,
    }


async def _needs(conn, study_id: int, total_owners: int) -> list[dict[str, Any]]:
    """按需求类别（价值主题）汇总卡片：卡数（正向 / 负向）、覆盖车主（支撑口碑去重）、卡数最多的几个主题。"""
    cur = await conn.execute(
        f"""
        SELECT {NEED}, count(*), count(*) FILTER (WHERE c.direction = '正向'),
               count(*) FILTER (WHERE c.direction = '负向')
        FROM cards c WHERE c.study_id = %s GROUP BY 1
        """,
        (study_id,),
    )
    rows = await cur.fetchall()
    cur = await conn.execute(
        f"""
        SELECT {NEED}, count(DISTINCT {OWNER})
        FROM cards c JOIN card_evidence ce ON ce.card_id = c.id AND ce.kind = 'support'
        JOIN reviews r ON r.id = ce.review_id
        WHERE c.study_id = %s GROUP BY 1
        """,
        (study_id,),
    )
    owners = dict(await cur.fetchall())
    cur = await conn.execute(
        f"SELECT {NEED}, c.theme, count(*) FROM cards c WHERE c.study_id = %s GROUP BY 1, 2 ORDER BY 3 DESC, 2",
        (study_id,),
    )
    themes: dict[str, list[dict[str, Any]]] = {}
    for need, theme, n in await cur.fetchall():
        themes.setdefault(need, []).append({"theme": theme, "cards": n})
    needs = [
        {"value_theme": need, "cards": n, "pos_cards": pos, "neg_cards": neg, "owners": owners.get(need, 0),
         "share": round(owners.get(need, 0) / total_owners, 4) if total_owners else 0,
         "themes": themes.get(need, [])[:3]}
        for need, n, pos, neg in rows
    ]
    # 卡多的在前，"其他"和没填的放最后
    needs.sort(key=lambda x: (x["value_theme"] in (OTHER_VALUE_THEME, UNFILLED), -x["cards"], x["value_theme"]))
    return needs


@router.get("/{study_id}/theme")
async def theme_detail(study_id: int, name: str) -> dict[str, Any]:
    async with await aconnect() as conn:
        study = await _study(conn, study_id)
        cur = await conn.execute(
            f"SELECT count(DISTINCT {OWNER}) FROM experiences e JOIN reviews r ON r.id = e.review_id "
            "WHERE e.study_id = %s AND e.theme IS NOT NULL AND e.in_scope IS NOT FALSE",
            (study_id,),
        )
        threshold = await _threshold(study["notes"], (await cur.fetchone())[0])

        cur = await conn.execute(
            f"""
            SELECT {POINT}, e.direction, count(DISTINCT {OWNER}), count(*)
            FROM experiences e JOIN reviews r ON r.id = e.review_id
            WHERE e.study_id = %s AND e.theme = %s AND e.in_scope IS NOT FALSE
            GROUP BY 1, 2
            """,
            (study_id, name),
        )
        groups = await cur.fetchall()
        if not groups:
            raise HTTPException(404, "主题不存在")
        # 每个要点、每个方向一条代表原话："体验"节点里长短适中的、有用数多的优先
        cur = await conn.execute(
            f"""
            SELECT DISTINCT ON (1, 2) {POINT}, e.direction, n.quote
            FROM experiences e
            JOIN experience_nodes n ON n.experience_id = e.id AND n.role = '体验'
            JOIN reviews r ON r.id = e.review_id
            WHERE e.study_id = %s AND e.theme = %s AND e.in_scope IS NOT FALSE
            ORDER BY 1, 2, (char_length(n.quote) BETWEEN 8 AND 60) DESC,
                     r.helpful_count DESC NULLS LAST, e.id
            """,
            (study_id, name),
        )
        quotes = {(p, d): q for p, d, q in await cur.fetchall()}
        cur = await conn.execute(
            "SELECT card_no, short_no, title, polarity, direction, point, main_scene, sub_scene, stage, owner_count, "
            "scene_note->'points' FROM cards WHERE study_id=%s AND theme=%s ORDER BY short_no",
            (study_id, name),
        )
        card_rows = await cur.fetchall()
        cur = await conn.execute(
            f"""
            SELECT e.main_scene, count(DISTINCT {OWNER})
            FROM experiences e JOIN reviews r ON r.id = e.review_id
            WHERE e.study_id = %s AND e.theme = %s AND e.in_scope IS NOT FALSE
            GROUP BY 1 ORDER BY 2 DESC, 1 NULLS FIRST
            """,
            (study_id, name),
        )
        scene_rows = await cur.fetchall()
        cur = await conn.execute(
            "SELECT category FROM study_themes WHERE study_id=%s AND theme=%s", (study_id, name),
        )
        cat = await cur.fetchone()

    points: dict[str, dict[str, Any]] = {}
    for point, direction, owners, exps in groups:
        p = points.setdefault(point, {
            "point": point, "pos_owners": 0, "neg_owners": 0, "pos_experiences": 0, "neg_experiences": 0,
            "pos_quote": None, "neg_quote": None, "cards": [],
        })
        side = "pos" if direction == "正向" else "neg"
        p[f"{side}_owners"], p[f"{side}_experiences"] = owners, exps
        p[f"{side}_quote"] = quotes.get((point, direction))
    for no, short_no, title, polarity, direction, point, main, sub, stage, owners, scene_points in card_rows:
        card = {"no": no, "short": short_label(short_no), "title": title, "polarity": polarity,
                "direction": direction, "scene": scene_text(main, sub, stage), "owners": owners,
                "scene_card": bool(scene_points)}
        # 场景卡（v4.11）挂到它包含的每个要点下面，注明这个要点在卡里几位车主
        for p in scene_points or []:
            if p.get("point") in points:
                points[p["point"]]["cards"].append({**card, "point_owners": p.get("owners", 0)})
        if point in points:
            points[point]["cards"].append(card)
    items = sorted(points.values(), key=lambda p: (-max(p["pos_owners"], p["neg_owners"]), p["point"]))
    for p in items:
        p["pos_passing"] = p["pos_owners"] >= threshold
        p["neg_passing"] = p["neg_owners"] >= threshold

    scenes = []
    no_scene = 0
    for main, owners in scene_rows:
        if not main:
            no_scene = owners
            continue
        scenes.append({"scene": main, "domain": domain_of(main), "owners": owners})
    return {
        "theme": name,
        "category": cat[0] if cat else OTHER_CATEGORY,
        "threshold": threshold,
        "points": items,
        "scenes": scenes[:12],
        "no_scene_owners": no_scene,
        "unlinked_cards": [
            {"no": c[0], "short": short_label(c[1]), "title": c[2]} for c in card_rows if c[5] not in points and not c[10]
        ],
    }
