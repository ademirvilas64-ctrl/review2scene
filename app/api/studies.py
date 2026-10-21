"""研究 API：发起研究、查询进度、列出体验。"""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import aconnect
from app.llm.config import load as load_settings

router = APIRouter()


class StudyIn(BaseModel):
    series_ids: list[int] = Field(min_length=1, max_length=20)
    autohome_ids: list[int] = Field(min_length=1, max_length=20)
    names: list[str] = Field(min_length=1, max_length=20)
    sources: list[str] = Field(default=["autohome"])
    initiator: str | None = Field(default=None, max_length=80)


def _short_id() -> str:
    return "R2S-" + secrets.token_hex(3).upper()


@router.post("")
async def create_study(body: StudyIn) -> dict:
    settings = await load_settings()
    if not settings.roles.get("extract") or not settings.roles["extract"].primary:
        raise HTTPException(
            status_code=503,
            detail="请先在设置页配置 extract 角色的模型，否则无法启动研究",
        )

    short_id = _short_id()
    async with await aconnect() as conn:
        # 确保所有 series 都在库里
        for sid, ah_id, name in zip(body.series_ids, body.autohome_ids, body.names):
            await conn.execute(
                "INSERT INTO series (id, autohome_id, name) VALUES (%s,%s,%s) "
                "ON CONFLICT (autohome_id) DO UPDATE SET name=EXCLUDED.name",
                (sid, ah_id, name),
            )

        cur = await conn.execute(
            "INSERT INTO studies (short_id, initiator, series_ids, sources, model_snapshot, params_snapshot) "
            "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
            (
                short_id,
                body.initiator,
                body.series_ids,
                body.sources,
                json.dumps(_role_snapshot(settings)),
                json.dumps(settings.params),
            ),
        )
        study_id = (await cur.fetchone())[0]

        # 为每个车系写第一页列表抓取任务
        for sid in body.series_ids:
            if "autohome" in body.sources:
                await conn.execute(
                    "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
                    (study_id, sid, "fetch_list", json.dumps({"page": 1})),
                )

    return {"id": study_id, "short_id": short_id}


def _role_snapshot(settings) -> dict[str, Any]:
    snap: dict[str, Any] = {}
    for role, rc in settings.roles.items():
        snap[role] = {
            "primary": rc.primary.model_name if rc.primary else None,
            "fallback": rc.fallback.model_name if rc.fallback else None,
            "thinking": rc.thinking,
        }
    return snap


@router.get("")
async def list_studies() -> list[dict]:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, short_id, initiator, series_ids, sources, status, created_at, updated_at "
            "FROM studies ORDER BY created_at DESC LIMIT 100"
        )
        rows = await cur.fetchall()
    return [
        {"id": r[0], "short_id": r[1], "initiator": r[2], "series_ids": r[3],
         "sources": r[4], "status": r[5], "created_at": r[6], "updated_at": r[7]}
        for r in rows
    ]


@router.get("/{study_id}/progress")
async def study_progress(study_id: int) -> dict:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, short_id, status, series_ids, sources, created_at FROM studies WHERE id=%s",
            (study_id,),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "研究不存在")
        s_id, short_id, status, series_ids, sources, created_at = row

        # 任务统计
        cur2 = await conn.execute(
            "SELECT task_type, status, count(*) FROM tasks WHERE study_id=%s GROUP BY task_type, status",
            (study_id,),
        )
        task_counts: dict[str, dict[str, int]] = {}
        for tt, ts, cnt in await cur2.fetchall():
            task_counts.setdefault(tt, {})[ts] = cnt

        # 口碑与抽取统计
        cur3 = await conn.execute(
            "SELECT count(*) FROM reviews r "
            "JOIN series s ON s.id=r.series_id WHERE s.id = ANY(%s)",
            (series_ids,),
        )
        review_count = (await cur3.fetchone())[0]

        cur4 = await conn.execute(
            "SELECT count(*) FROM extractions e "
            "JOIN reviews r ON r.id=e.review_id "
            "JOIN series s ON s.id=r.series_id WHERE s.id = ANY(%s) AND e.result IS NOT NULL",
            (series_ids,),
        )
        extracted_count = (await cur4.fetchone())[0]

    return {
        "id": s_id, "short_id": short_id, "status": status,
        "created_at": created_at,
        "reviews_fetched": review_count,
        "reviews_extracted": extracted_count,
        "tasks": task_counts,
    }


@router.get("/{study_id}/experiences")
async def study_experiences(
    study_id: int,
    polarity: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT series_ids FROM studies WHERE id=%s", (study_id,)
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "研究不存在")
        series_ids: list[int] = row[0]

        # 展开 extractions.result（JSONB array）
        polarity_filter = "AND exp->>'polarity' = %s" if polarity else ""
        params: list[Any] = [series_ids]
        if polarity:
            params.append(polarity)
        params += [limit, offset]

        cur2 = await conn.execute(
            f"""
            SELECT
              e.id AS extraction_id,
              r.show_id, r.spec_name, r.syear, r.post_time, r.series_id,
              exp
            FROM extractions e
            JOIN reviews r ON r.id = e.review_id
            JOIN series s ON s.id = r.series_id
            CROSS JOIN LATERAL jsonb_array_elements(e.result) AS exp
            WHERE s.id = ANY(%s)
              AND e.result IS NOT NULL
              {polarity_filter}
            ORDER BY r.post_time DESC
            LIMIT %s OFFSET %s
            """,
            params,
        )
        items = []
        for row2 in await cur2.fetchall():
            extraction_id, show_id, spec_name, syear, post_time, series_id, exp = row2
            items.append({
                "extraction_id": extraction_id,
                "show_id": show_id,
                "spec_name": spec_name,
                "syear": syear,
                "post_time": str(post_time) if post_time else None,
                "series_id": series_id,
                "autohome_url": f"https://k.autohome.com.cn/detail/view_{show_id}.html",
                **exp,
            })

        cur3 = await conn.execute(
            f"""
            SELECT count(*)
            FROM extractions e
            JOIN reviews r ON r.id = e.review_id
            JOIN series s ON s.id = r.series_id
            CROSS JOIN LATERAL jsonb_array_elements(e.result) AS exp
            WHERE s.id = ANY(%s) AND e.result IS NOT NULL {polarity_filter}
            """,
            params[: 2 if polarity else 1],
        )
        total = (await cur3.fetchone())[0]

    return {"total": total, "limit": limit, "offset": offset, "items": items}
