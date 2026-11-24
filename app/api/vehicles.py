"""车系搜索 API（PLAN §5.1 v4.14）：先在本地车型库里模糊匹配，一个都没对上再问汽车之家搜索接口。"""

from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, HTTPException, Query

from app.db import aconnect
from app.sources.autohome import AutohomeBlocked, AutohomeClient, normalize_query
from app.vehicle_catalog import ensure_catalog, load_index, review_counts, studied_ids
from app.vehicle_search import hit_dict

logger = logging.getLogger(__name__)
router = APIRouter()

COUNT_INTERVAL_S = 1.0  # 查口碑数：每秒最多一款
_count_lock = asyncio.Lock()
_count_last = 0.0


def _vehicle(item: dict, counts: dict[int, tuple[int | None, bool]], studied: set[int]) -> dict:
    count, fresh = counts.get(item["seriesid"], (None, False))
    return {**item, "review_count": count, "count_fresh": fresh, "studied": item["seriesid"] in studied}


async def _autohome_search(query: str) -> list[dict]:
    """汽车之家搜索接口（车型库取不到、或库里一个都没对上时用），几种写法的结果去重合并。"""
    seen: dict[int, dict] = {}
    async with AutohomeClient(interval_ms=800, jitter_ms=200) as ah:
        for variant in normalize_query(query):
            try:
                results = await ah.search_series(variant)
            except AutohomeBlocked as exc:
                logger.warning("车型搜索被汽车之家拦截，停止：%s", exc)
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("车型搜索失败：%s", exc)
                continue
            for r in results:
                seen.setdefault(r["seriesid"], {
                    "seriesid": r["seriesid"], "seriesname": r["seriesname"], "brand": r["brand"],
                    "on_sale": True, "match": "autohome", "reason": "汽车之家搜索结果",
                })
    return list(seen.values())


@router.get("/search")
async def search_vehicles(q: str = Query(..., max_length=60)) -> dict:
    """返回 {items: 排好序的前 30 个, total: 一共对上几个, suggestions: 你是不是要找, source}。"""
    query = q.strip()
    async with await aconnect() as conn:
        size = await ensure_catalog(conn)
        index = await load_index(conn)
        studied = await studied_ids(conn)
        items: list[dict] = []
        total = 0
        if index and query:
            hits, total = index.search(query, studied)
            items = [hit_dict(h) for h in hits]
        source = "catalog"
        if not items and query:
            items = await _autohome_search(query)
            total = len(items)
            source = "autohome"
        suggestions: list[dict] = []
        if not items and index:
            suggestions = [
                {"seriesid": e.id, "seriesname": e.name, "brand": e.brand, "on_sale": e.on_sale}
                for e in index.suggest(query, studied)
            ]
        counts = await review_counts(conn, [x["seriesid"] for x in items + suggestions])
    return {
        "query": query,
        "items": [_vehicle(x, counts, studied) for x in items],
        "total": total,
        "suggestions": [_vehicle(x, counts, studied) for x in suggestions],
        "source": source,
        "catalog_size": size,
    }


@router.post("/{series_id}/review-count")
async def vehicle_review_count(series_id: int) -> dict:
    """查一款车在汽车之家上的口碑总数（搜索结果里没研究过的车，前端逐个来查；一周内查过的不重查）。"""
    global _count_last
    async with await aconnect() as conn:
        known = (await review_counts(conn, [series_id])).get(series_id)
        if known and known[0] is not None and known[1]:
            return {"seriesid": series_id, "review_count": known[0]}
        async with _count_lock:
            wait = COUNT_INTERVAL_S - (time.monotonic() - _count_last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                async with AutohomeClient(interval_ms=0, jitter_ms=0, max_retries=1) as ah:
                    count = await ah.series_review_count(series_id)
            except AutohomeBlocked as exc:
                logger.warning("查口碑数时被汽车之家拦截，停止：%s", exc)
                raise HTTPException(503, "汽车之家暂时拦截了查询，口碑数先不查") from exc
            except Exception as exc:  # noqa: BLE001
                raise HTTPException(502, f"口碑数没查到：{exc}") from exc
            finally:
                _count_last = time.monotonic()
        await conn.execute(
            "UPDATE vehicle_catalog SET review_count=%s, review_checked_at=now() WHERE autohome_id=%s",
            (count, series_id),
        )
    return {"seriesid": series_id, "review_count": count}
