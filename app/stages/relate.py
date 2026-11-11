"""与场景库已有卡片的关系（PLAN §6.8）。

比对依据：同用车场景 + 文本相似度；场景库的"主题"即产品子类（§6.4）。v4.10 起平台只判到用车场景一级，
所以"同一个场景"从场景单元（主场景 › 子场景 › 用车阶段）放宽为同一个用车场景。
- 补证据：同一用车场景里有高度相似的卡 → 不新增，导出为"给 #id 追加证据"。
- 有相关：同一主题下有卡，或同一用车场景里有文字沾边的卡（相似度不低于 RELATED_MIN_SCORE），但关注点不同
  → 照常新增，附"相关 #id"。v4.10 前同一场景单元就算相关；只判用车场景后，一个场景下场景库有十几张卡
  （通用 / 特殊场景 17 张），只看同场景的话 ES8 验证时 300 张卡全成了"有相关"。
- 新卡：场景库里没有同类卡片。
相似度分数存进 relation_refs，方便以后按评审结果调阈值。
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import Any

from app.db import aconnect
from app.stages.cards import similarity
from app.taxonomy import load_library

logger = logging.getLogger(__name__)

EVIDENCE_THRESHOLD = 0.30   # 同用车场景且相似度不低于它 → 补证据
RELATED_MIN_SCORE = 0.05    # 同用车场景还要相似度不低于它才算有相关
MAX_RELATED = 3


def story_title(story: dict[str, Any]) -> str:
    if story.get("title"):
        return str(story["title"])
    m = re.match(r"^\[([^\]]+)\]", str(story.get("story") or ""))
    return m.group(1).strip() if m else str(story.get("oldTag") or story.get("subScene") or "")


def story_body(story: dict[str, Any]) -> str:
    return re.sub(r"^\[[^\]]+\]\s*", "", str(story.get("story") or "")).strip()


def relation_score(card: dict[str, Any], story: dict[str, Any]) -> float:
    title = similarity(card.get("title") or "", story_title(story))
    body = similarity(
        " ".join([card.get("pain") or "", card.get("insight") or "", story_body(card)]),
        " ".join([str(story.get("pain") or ""), str(story.get("insight") or ""), story_body(story)]),
    )
    return round(0.5 * title + 0.5 * body, 3)


def classify(card: dict[str, Any], library: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """card 用场景库字段名。返回 (关系, [{id, title, score}])。"""
    scene = card.get("mainScene")
    same_unit = [s for s in library if scene and s.get("mainScene") == scene]
    topic = card.get("productSubcategory")
    # 同一主题的不管在不在同一用车场景都算相关（同场景里的同主题卡不受相似度下限限制）
    same_topic = [s for s in library if topic and s.get("productSubcategory") == topic]

    def ref(s: dict[str, Any], score: float) -> dict[str, Any]:
        return {"id": str(s.get("id")), "title": story_title(s), "score": score}

    unit_scored = sorted(((relation_score(card, s), s) for s in same_unit), key=lambda x: -x[0])
    if unit_scored and unit_scored[0][0] >= EVIDENCE_THRESHOLD:
        return "补证据", [ref(unit_scored[0][1], unit_scored[0][0])]
    topic_scored = sorted(((relation_score(card, s), s) for s in same_topic), key=lambda x: -x[0])
    related: list[dict[str, Any]] = []
    for sc, s in [(sc, s) for sc, s in unit_scored[:2] if sc >= RELATED_MIN_SCORE] + topic_scored[:2]:
        if str(s.get("id")) not in {r["id"] for r in related}:
            related.append(ref(s, sc))
    if related:
        return "有相关", related[:MAX_RELATED]
    return "新卡", []


async def run_relate(study_id: int) -> dict[str, Any]:
    async with await aconnect() as conn:
        library, info = await load_library(conn)
        cur = await conn.execute(
            "SELECT id, title, story, pain, insight, main_scene, sub_scene, stage, product_subcategory "
            "FROM cards WHERE study_id=%s",
            (study_id,),
        )
        rows = await cur.fetchall()
        counts: Counter[str] = Counter()
        async with conn.transaction():
            for card_id, title, story, pain, insight, main, sub, stage, subcat in rows:
                card = {"title": title, "story": story, "pain": pain, "insight": insight,
                        "mainScene": main, "subScene": sub, "stage": stage, "productSubcategory": subcat}
                relation, refs = classify(card, library)
                counts[relation] += 1
                await conn.execute(
                    "UPDATE cards SET relation=%s, relation_refs=%s WHERE id=%s",
                    (relation, json.dumps(refs, ensure_ascii=False), card_id),
                )
            notes = {"library": info, "counts": dict(counts)}
            if not library:
                notes["warning"] = "场景库没有同步到，全部暂按新卡处理"
            await conn.execute(
                "UPDATE studies SET stage_notes = stage_notes || jsonb_build_object('relate', %s::jsonb) WHERE id=%s",
                (json.dumps(notes, ensure_ascii=False, default=str), study_id),
            )
    logger.info("研究 %d 与场景库比对完成：%s", study_id, notes)
    return notes
