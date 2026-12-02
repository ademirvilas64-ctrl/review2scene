"""车型库的存取与更新（PLAN §5.1 v4.14）。

- 车型库是空的：这次搜索先同步取一次（一个文件，一两秒）。
- 超过 7 天没更新：这次搜索照旧用旧的，后台顺带更新。
- 取失败（网络、被拦）：10 分钟内不再试，搜索退回汽车之家搜索接口；被拦时只记日志，不绕过。
几个进程同时要更新时，用数据库咨询锁排队，只有一个在取。
web 进程里按车型库的版本（车系数、最近更新时刻）缓存内存索引，版本变了才重建。
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from app.db import aconnect
from app.sources.autohome import AutohomeBlocked, AutohomeClient
from app.vehicle_search import CatalogIndex

logger = logging.getLogger(__name__)

REFRESH_AFTER = timedelta(days=7)
COUNT_FRESH = timedelta(days=7)
RETRY_AFTER_S = 600
LOCK_KEY = 20261114  # 更新车型库的咨询锁

_failed_at = -RETRY_AFTER_S * 2.0
_refresh_task: asyncio.Task | None = None
_index: CatalogIndex | None = None
_index_version: tuple[int, datetime | None] | None = None
_index_lock = asyncio.Lock()


async def catalog_version(conn) -> tuple[int, datetime | None]:
    cur = await conn.execute("SELECT count(*), max(updated_at) FROM vehicle_catalog")
    count, latest = await cur.fetchone()
    return int(count), latest


async def refresh_catalog(wait: bool) -> int:
    """取车型库写进数据库，返回车系数。别的进程正在更新时：wait 为真就等它做完，否则直接返回 0。"""
    global _failed_at
    async with await aconnect() as conn:
        if wait:
            await conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        else:
            cur = await conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,))
            if not (await cur.fetchone())[0]:
                return 0
        try:
            count, latest = await catalog_version(conn)
            if count and latest and datetime.now(timezone.utc) - latest < REFRESH_AFTER:
                return count  # 排队时别人已经更新好了
            try:
                async with AutohomeClient(max_retries=2) as ah:
                    rows = await ah.fetch_catalog()
            except AutohomeBlocked as exc:
                _failed_at = time.monotonic()
                logger.warning("更新车型库时被汽车之家拦截，停止，不绕过：%s", exc)
                return count
            except Exception as exc:  # noqa: BLE001 — 取不到就退回搜索接口
                _failed_at = time.monotonic()
                logger.warning("更新车型库失败：%s", exc)
                return count
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.executemany(
                        "INSERT INTO vehicle_catalog (autohome_id, brand, brand_id, factory, name, on_sale) "
                        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (autohome_id) DO UPDATE SET "
                        "brand = EXCLUDED.brand, brand_id = EXCLUDED.brand_id, factory = EXCLUDED.factory, "
                        "name = EXCLUDED.name, on_sale = EXCLUDED.on_sale, updated_at = now()",
                        [(r["seriesid"], r["brand"], r["brand_id"], r["factory"], r["name"], r["on_sale"]) for r in rows],
                    )
                # 文件明显不完整时不删旧的
                if len(rows) >= 1000:
                    await conn.execute("DELETE FROM vehicle_catalog WHERE updated_at < now()")
            logger.info("车型库已更新：%d 款车系", len(rows))
            return len(rows)
        finally:
            await conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))


def _schedule_refresh() -> None:
    global _refresh_task
    if _refresh_task and not _refresh_task.done():
        return
    _refresh_task = asyncio.create_task(refresh_catalog(wait=False))


async def ensure_catalog(conn) -> int:
    """搜索前调用：车型库是空的先取一次；过期了后台更新。返回现有车系数。"""
    count, latest = await catalog_version(conn)
    can_try = time.monotonic() - _failed_at > RETRY_AFTER_S
    if count == 0 and can_try:
        await refresh_catalog(wait=True)
        count, latest = await catalog_version(conn)
    elif latest and datetime.now(timezone.utc) - latest > REFRESH_AFTER and can_try:
        _schedule_refresh()
    return count


async def load_index(conn) -> CatalogIndex | None:
    """车型库的内存索引；车型库版本变了才重建（4000 款约 0.5 秒，放到线程里做）。"""
    global _index, _index_version
    version = await catalog_version(conn)
    if version[0] == 0:
        return None
    if _index is not None and _index_version == version:
        return _index
    async with _index_lock:
        if _index is not None and _index_version == version:
            return _index
        cur = await conn.execute("SELECT autohome_id, name, brand, on_sale, factory FROM vehicle_catalog")
        rows = [
            {"seriesid": a, "name": n, "brand": b, "on_sale": s, "factory": f}
            for a, n, b, s, f in await cur.fetchall()
        ]
        _index = await asyncio.to_thread(CatalogIndex.from_rows, rows)
        _index_version = version
        return _index


async def review_counts(conn, ids: list[int]) -> dict[int, tuple[int | None, bool]]:
    """{车系: (口碑数, 是否一周内查过)}：研究过的车用抓取时记下的总数，其余用车型库里查到的。"""
    if not ids:
        return {}
    cur = await conn.execute(
        "SELECT autohome_id, review_count, review_checked_at > now() - %s FROM vehicle_catalog "
        "WHERE autohome_id = ANY(%s)",
        (COUNT_FRESH, ids),
    )
    out = {sid: (count, bool(fresh)) for sid, count, fresh in await cur.fetchall()}
    cur = await conn.execute(
        "SELECT autohome_id, review_count FROM series WHERE autohome_id = ANY(%s) AND review_count IS NOT NULL",
        (ids,),
    )
    for sid, count in await cur.fetchall():
        out[sid] = (count, True)
    return out


async def studied_ids(conn) -> set[int]:
    """研究库里有研究的车型（删掉的研究不算，v4.18）。"""
    cur = await conn.execute(
        "SELECT DISTINCT s.autohome_id FROM series s JOIN studies st ON s.id = ANY(st.series_ids) WHERE st.deleted_at IS NULL"
    )
    return {r[0] for r in await cur.fetchall()}
