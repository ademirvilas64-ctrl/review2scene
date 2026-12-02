"""多研究合并查看 API（PLAN §7.10 v4.12）：把几个研究的全部卡放到一页里看，排列和单个研究一样。

v4.15：出 idea 的研究给的是座舱 idea（cards.kind = idea），前端按 10 个用车场景分组；话题小结一起带上。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.studies import _series_names, card_list_payload, export_response, load_card_list, load_topics
from app.db import aconnect
from app.export import load_cards

router = APIRouter()
MAX_STUDIES = 20


def study_ids(text: str) -> list[int]:
    """网址里的 studies=4,6,8：去重、保持顺序。"""
    ids = list(dict.fromkeys(int(x) for x in text.split(",") if x.strip().isdigit()))
    if not ids:
        raise HTTPException(400, "没有选研究")
    if len(ids) > MAX_STUDIES:
        raise HTTPException(400, f"一次最多合并 {MAX_STUDIES} 个研究")
    return ids


async def _studies(conn, ids: list[int]) -> tuple[list[tuple], list[str]]:
    """(要合并的研究, 其中已删除的研究编号)。不存在的、删掉的研究跳过（v4.18）。"""
    cur = await conn.execute(
        "SELECT id, short_id, status, series_ids, pipeline, deleted_at IS NOT NULL FROM studies WHERE id = ANY(%s)", (ids,),
    )
    found = {r[0]: r for r in await cur.fetchall()}
    return [found[i][:5] for i in ids if i in found and not found[i][5]], [found[i][1] for i in ids if i in found and found[i][5]]


@router.get("/cards")
async def merged_cards(studies: str = "") -> dict:
    ids = study_ids(studies)
    async with await aconnect() as conn:
        rows, deleted = await _studies(conn, ids)
        if not rows:
            raise HTTPException(404, "这几个研究都不存在或已删除")
        names = await _series_names(conn, sorted({s for r in rows for s in r[3]}))
        items, themes, sections = await load_card_list(conn, [r[0] for r in rows])
        topics = await load_topics(conn, [r[0] for r in rows if r[4] == "ideas"])
    counts: dict[int, int] = {}
    for item in items:
        counts[item["study_id"]] = counts.get(item["study_id"], 0) + 1
    payload = await card_list_payload(items, themes, sections)
    return {
        "studies": [
            {"id": r[0], "short_id": r[1], "status": r[2], "cards": counts.get(r[0], 0),
             "vehicles": [names.get(s, str(s)) for s in r[3]], "pipeline": r[4]}
            for r in rows
        ],
        **payload,
        "notes": {},  # 各研究的出卡说明不在合并页显示
        "topics": topics,
        "deleted": deleted,
    }


class MergedExportIn(BaseModel):
    studies: list[int] = Field(min_length=1, max_length=MAX_STUDIES)
    cards: list[int] = Field(default_factory=list, max_length=20000)
    format: str = Field("xlsx", pattern="^(csv|xlsx|json)$")
    kind: str = Field("cards", pattern="^(cards|append)$")
    nickname: bool = False


@router.post("/export")
async def merged_export(body: MergedExportIn) -> Response:
    async with await aconnect() as conn:
        rows, _ = await _studies(conn, body.studies)
        selected: list[dict[str, Any]] = (
            await load_cards(conn, [r[0] for r in rows], body.cards or None) if rows else []
        )
    return export_response(selected, body.format, body.kind, body.nickname, f"口碑场景卡_合并{len(rows)}个研究")
