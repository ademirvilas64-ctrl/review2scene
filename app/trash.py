"""删除研究（PLAN v4.18）：先放进「最近删除」，3 天内谁都能恢复，到期彻底删除。

- 删除：记下删除时间和谁删的；还在研究的停下——没开始的任务删掉，正在跑的跑完后不再往下推进（worker 见 deleted_at），
  研究记成出错「删除时还没做完，已停下」，恢复后也不能接着做。
- 恢复：清掉删除标记，结果、标记、改过的 3.0 方向都还在（删除时什么都没动）。
- 彻底删除：只删研究自己的东西（idea / 场景卡、车主体验、主题、话题小结、标记、改过的方向、小红书搜索记录都随 studies 级联）；
  车主口碑、抽取结果按车型存，留给以后的研究用。tasks 没设级联，先删。
"""

from __future__ import annotations

import logging
from datetime import timedelta

logger = logging.getLogger(__name__)

RESTORE_DAYS = 3
RESTORE_WINDOW = timedelta(days=RESTORE_DAYS)
STOPPED_SUMMARY = "删除时还没做完，已停下"
ACTIVE = ("pending", "running")


async def delete_studies(conn, study_ids: list[int], by: str) -> list[int]:
    """放进最近删除，返回这次真正删掉的研究 id（已经删过的不算）。"""
    async with conn.transaction():
        cur = await conn.execute(
            "UPDATE studies SET deleted_at = now(), deleted_by = %s "
            "WHERE id = ANY(%s) AND deleted_at IS NULL RETURNING id, status",
            (by, study_ids),
        )
        rows = await cur.fetchall()
        active = [sid for sid, status in rows if status in ACTIVE]
        if active:
            await conn.execute(
                "DELETE FROM tasks WHERE study_id = ANY(%s) AND status IN ('pending', 'retry')", (active,),
            )
            await conn.execute(
                "UPDATE studies SET status = 'failed', error_summary = %s, updated_at = now() WHERE id = ANY(%s)",
                (STOPPED_SUMMARY, active),
            )
    return [sid for sid, _ in rows]


async def restore_studies(conn, study_ids: list[int]) -> list[int]:
    """恢复还在 3 天以内的；过期的（正等着彻底删除）不恢复。"""
    cur = await conn.execute(
        "UPDATE studies SET deleted_at = NULL, deleted_by = NULL "
        "WHERE id = ANY(%s) AND deleted_at IS NOT NULL AND deleted_at > now() - %s RETURNING id",
        (study_ids, RESTORE_WINDOW),
    )
    return [r[0] for r in await cur.fetchall()]


async def purge_expired(conn) -> list[int]:
    """彻底删除删了满 3 天的研究，返回删掉的 id。"""
    cur = await conn.execute(
        "SELECT id FROM studies WHERE deleted_at IS NOT NULL AND deleted_at <= now() - %s", (RESTORE_WINDOW,),
    )
    ids = [r[0] for r in await cur.fetchall()]
    if ids:
        async with conn.transaction():
            await conn.execute("DELETE FROM tasks WHERE study_id = ANY(%s)", (ids,))
            await conn.execute("DELETE FROM studies WHERE id = ANY(%s)", (ids,))
        logger.info("彻底删除了 %d 项研究：%s", len(ids), ids)
    return ids
