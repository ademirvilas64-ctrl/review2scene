"""Worker 主循环（M1）：任务调度 + 汽车之家采集 + 体验抽取，流水线边抓边抽。

任务队列用 Postgres SKIP LOCKED，支持多 worker 实例并发而不会抢锁。
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from app.db import aconnect, connect
from app.llm.config import load as load_settings, param_int
from app.sources.autohome import AutohomeClient
from app.stages.extract import extract_review

logger = logging.getLogger(__name__)

POLL_INTERVAL = 3      # 秒：没任务时等多久再轮询
MAX_ATTEMPTS = 3       # 任务失败最多重试几次


async def _claim_task(conn: psycopg.AsyncConnection) -> dict | None:
    """从任务队列里取一条 pending/retry 任务，加锁。"""
    cur = await conn.execute(
        """
        SELECT id, study_id, series_id, task_type, payload
        FROM tasks
        WHERE status IN ('pending', 'retry') AND scheduled_at <= now()
        ORDER BY scheduled_at
        LIMIT 1
        FOR UPDATE SKIP LOCKED
        """,
    )
    row = await cur.fetchone()
    if row is None:
        return None
    cols = ["id", "study_id", "series_id", "task_type", "payload"]
    return dict(zip(cols, row))


async def _mark(conn: psycopg.AsyncConnection, task_id: int, status: str, error: str | None = None) -> None:
    await conn.execute(
        """
        UPDATE tasks SET status=%s, last_error=%s, finished_at=now(),
          attempts = attempts + 1
        WHERE id=%s
        """,
        (status, error, task_id),
    )


async def _handle_fetch_list(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    """抓取一页口碑列表，把 fetch_detail 任务写进队列。"""
    payload = task["payload"] or {}
    series_id: int = task["series_id"]
    study_id: int = task["study_id"]
    page: int = payload.get("page", 1)

    interval_ms = param_int(settings.params, "autohome_interval_ms", 1500)
    jitter_ms = param_int(settings.params, "autohome_interval_jitter", 500)

    async with AutohomeClient(interval_ms=interval_ms, jitter_ms=jitter_ms) as ah:
        cur = await conn.execute("SELECT autohome_id FROM series WHERE id=%s", (series_id,))
        row = await cur.fetchone()
        if not row:
            raise ValueError(f"series {series_id} 不存在")
        ah_id: int = row[0]
        result = await ah.fetch_review_list_page(ah_id, page)

    items = result.get("list") or []
    total_pages = result.get("pagecount") or 1
    rowcount = result.get("rowcount") or 0

    # 更新 series.review_count
    await conn.execute(
        "UPDATE series SET review_count=%s, fetched_at=now() WHERE id=%s",
        (rowcount, series_id),
    )

    now = datetime.now(timezone.utc)
    for item in items:
        show_id = item.get("showId") or item.get("show_id") or ""
        if not show_id:
            continue
        # 幂等：已有的 review 跳过
        cur2 = await conn.execute("SELECT 1 FROM reviews WHERE show_id=%s", (show_id,))
        if await cur2.fetchone():
            continue
        # 写 review 基础行（sections 和 raw_html 等 fetch_detail 来填）
        cur3 = await conn.execute(
            """
            INSERT INTO reviews
              (autohome_id, series_id, show_id, spec_name, syear, post_time,
               username, is_auth, distance, buy_price, bought_date,
               ownership_period, score_list, helpful_count, view_count)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (show_id) DO NOTHING
            RETURNING id
            """,
            (
                item.get("Koubeiid") or item.get("infoId") or 0,
                series_id,
                show_id,
                item.get("specname"),
                item.get("syear"),
                item.get("posttime"),
                item.get("username"),
                item.get("isauth") == "1",
                item.get("distance"),
                item.get("buyprice"),
                item.get("boughtDate"),
                item.get("carOwnershipPeriod"),
                json.dumps(item.get("scoreList"), ensure_ascii=False) if item.get("scoreList") else None,
                item.get("helpfulcount"),
                item.get("viewcount"),
            ),
        )
        row3 = await cur3.fetchone()
        if row3:
            review_id = row3[0]
            await conn.execute(
                "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
                (study_id, series_id, "fetch_detail",
                 json.dumps({"review_id": review_id, "show_id": show_id})),
            )

    # 如果还有下一页，写 fetch_list 任务
    if page < total_pages:
        await conn.execute(
            "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
            (study_id, series_id, "fetch_list", json.dumps({"page": page + 1})),
        )


async def _handle_fetch_detail(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    payload = task["payload"] or {}
    review_id: int = payload["review_id"]
    show_id: str = payload["show_id"]

    interval_ms = param_int(settings.params, "autohome_interval_ms", 1500)
    jitter_ms = param_int(settings.params, "autohome_interval_jitter", 500)

    async with AutohomeClient(interval_ms=interval_ms, jitter_ms=jitter_ms) as ah:
        raw_html, sections = await ah.fetch_review_detail(show_id)

    await conn.execute(
        "UPDATE reviews SET raw_html=%s, sections=%s, fetched_at=now() WHERE id=%s",
        (raw_html, json.dumps(sections, ensure_ascii=False), review_id),
    )
    # 抽取任务紧跟着写进去（边抓边抽）
    await conn.execute(
        "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)"
        "  ON CONFLICT DO NOTHING",
        (task["study_id"], task["series_id"], "extract",
         json.dumps({"review_id": review_id})),
    )


async def _handle_extract(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    payload = task["payload"] or {}
    review_id: int = payload["review_id"]

    cur = await conn.execute(
        "SELECT sections, spec_name, syear, post_time, username, distance, buy_price FROM reviews WHERE id=%s",
        (review_id,),
    )
    row = await cur.fetchone()
    if not row:
        raise ValueError(f"review {review_id} 不存在")
    sections_raw, spec_name, syear, post_time, username, distance, buy_price = row
    sections = sections_raw if isinstance(sections_raw, dict) else json.loads(sections_raw or "{}")
    meta = {
        "spec_name": spec_name, "syear": syear,
        "post_time": str(post_time) if post_time else None,
        "username": username, "distance": distance, "buy_price": buy_price,
    }

    role_cfg = settings.roles.get("extract")
    if not role_cfg or not role_cfg.primary:
        raise RuntimeError("未配置 extract 角色的模型，请先在设置页填写")

    model_cfg = role_cfg.primary
    experiences, error = await extract_review(
        review_id=review_id, sections=sections, meta=meta, model_cfg=model_cfg,
    )
    if error and not experiences:
        raise RuntimeError(error)


_HANDLERS = {
    "fetch_list": _handle_fetch_list,
    "fetch_detail": _handle_fetch_detail,
    "extract": _handle_extract,
}


async def _run_one(task: dict) -> None:
    settings = await load_settings()
    handler = _HANDLERS.get(task["task_type"])
    if not handler:
        logger.warning("未知任务类型：%s", task["task_type"])
        return

    async with await aconnect() as conn:
        try:
            await handler(conn, task, settings)
            await _mark(conn, task["id"], "done")
        except Exception as exc:
            attempts = task.get("attempts", 0) + 1
            status = "failed" if attempts >= MAX_ATTEMPTS else "retry"
            error_msg = f"{type(exc).__name__}: {exc}"[:500]
            logger.warning(
                "任务 %d (%s) 失败（第 %d 次）：%s → %s",
                task["id"], task["task_type"], attempts, error_msg, status,
            )
            await conn.execute(
                "UPDATE tasks SET status=%s, last_error=%s, attempts=attempts+1, "
                "scheduled_at = now() + make_interval(secs => %s) WHERE id=%s",
                (status, error_msg, min(2 ** attempts * 2, 120), task["id"]),
            )


async def _loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            async with await aconnect() as conn:
                task = await _claim_task(conn)
            if task:
                await _run_one(task)
            else:
                await asyncio.sleep(POLL_INTERVAL)
        except Exception:
            logger.exception("worker 主循环异常，等待后继续")
            await asyncio.sleep(POLL_INTERVAL)


async def _heartbeat(stop: asyncio.Event) -> None:
    """复用 M0 心跳，保持写入。"""
    from app.worker.main import HEARTBEAT_DDL, HEARTBEAT_UPSERT
    import socket
    from datetime import datetime, timezone
    worker_id = socket.gethostname()
    started_at = datetime.now(timezone.utc)
    while not stop.is_set():
        try:
            async with await aconnect() as conn:
                await conn.execute(HEARTBEAT_DDL)
                await conn.execute(HEARTBEAT_UPSERT, (worker_id, started_at))
        except Exception:
            pass
        await asyncio.sleep(10)


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    async def main() -> None:
        await asyncio.gather(_loop(stop), _heartbeat(stop))

    asyncio.run(main())
