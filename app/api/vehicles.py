"""车系搜索 API：根据用户输入的名称返回汽车之家候选车系列表。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import aconnect
from app.sources.autohome import AutohomeClient, normalize_query

router = APIRouter()


@router.get("/search")
async def search_vehicles(q: str) -> list[dict]:
    """搜索并返回候选车系（去重合并多个查询变体的结果）。"""
    variants = normalize_query(q.strip())
    seen: dict[int, dict] = {}

    async with AutohomeClient(interval_ms=800, jitter_ms=200) as ah:
        for variant in variants:
            try:
                results = await ah.search_series(variant)
            except Exception:
                continue
            for r in results:
                sid = r["seriesid"]
                if sid not in seen:
                    seen[sid] = r

    # 用数据库里已有的口碑条数补充信息
    if seen:
        async with await aconnect() as conn:
            placeholders = ",".join(["%s"] * len(seen))
            cur = await conn.execute(
                f"SELECT autohome_id, review_count FROM series WHERE autohome_id IN ({placeholders})",
                list(seen.keys()),
            )
            for row in await cur.fetchall():
                if row[0] in seen and row[1]:
                    seen[row[0]]["review_count"] = row[1]

    return list(seen.values())
