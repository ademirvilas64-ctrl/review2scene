"""Worker 主循环（M2）：任务调度 + 汽车之家采集 + 体验抽取，流水线边抓边抽。

M2 新增：
- 全局 LLM 并发信号量（llm_concurrency 参数）
- 汽车之家全局限速（autohome_interval_ms 参数）
- 研究状态自动跟踪（pending → running → done / failed）
- 任务全部完成后自动更新研究状态

任务队列用 Postgres SKIP LOCKED，支持多 worker 实例并发而不会抢锁。
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import socket
from datetime import datetime, timezone

import psycopg

from app.db import aconnect, connect
from app.llm.config import load as load_settings, param_int
from app.sources.autohome import AutohomeClient, AutohomeBlocked
from app.stages.extract import extract_review
from app.worker.semaphores import autohome_wait, configure as configure_sems, llm_semaphore

logger = logging.getLogger(__name__)

POLL_INTERVAL = 3
MAX_ATTEMPTS = 3


async def _claim_task(conn: psycopg.AsyncConnection) -> dict | None:
    cur = await conn.execute(
        """
        SELECT id, study_id, series_id, task_type, payload, attempts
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
    cols = ["id", "study_id", "series_id", "task_type", "payload", "attempts"]
    task = dict(zip(cols, row))
    # 标记为 running
    await conn.execute(
        "UPDATE tasks SET status='running', started_at=now() WHERE id=%s",
        (task["id"],),
    )
    return task


async def _mark_done(conn: psycopg.AsyncConnection, task_id: int) -> None:
    await conn.execute(
        "UPDATE tasks SET status='done', finished_at=now(), attempts=attempts+1 WHERE id=%s",
        (task_id,),
    )


async def _mark_failed(conn: psycopg.AsyncConnection, task_id: int, attempts: int, error: str) -> None:
    status = "failed" if attempts >= MAX_ATTEMPTS else "retry"
    backoff = min(2 ** attempts * 2, 120)
    await conn.execute(
        "UPDATE tasks SET status=%s, last_error=%s, attempts=attempts+1, "
        "scheduled_at=now() + make_interval(secs=>%s), finished_at=CASE WHEN %s='failed' THEN now() ELSE NULL END "
        "WHERE id=%s",
        (status, error, backoff, status, task_id),
    )


async def _update_study_status(conn: psycopg.AsyncConnection, study_id: int) -> None:
    """全部任务完成后把研究状态从 running 改为 done；有失败任务则改为 failed。"""
    cur = await conn.execute(
        """
        SELECT
          COUNT(*) FILTER (WHERE status NOT IN ('done','failed')) AS active,
          COUNT(*) FILTER (WHERE status = 'failed') AS failed
        FROM tasks WHERE study_id=%s
        """,
        (study_id,),
    )
    row = await cur.fetchone()
    active, failed = row
    if active == 0:
        new_status = "failed" if failed > 0 else "done"
        await conn.execute(
            "UPDATE studies SET status=%s, updated_at=now() WHERE id=%s AND status='running'",
            (new_status, study_id),
        )
        logger.info("研究 %d → %s（active=%d failed=%d）", study_id, new_status, active, failed)


async def _ensure_study_running(conn: psycopg.AsyncConnection, study_id: int) -> None:
    await conn.execute(
        "UPDATE studies SET status='running', updated_at=now() WHERE id=%s AND status='pending'",
        (study_id,),
    )


# ── 任务处理器 ────────────────────────────────────────────────────────────────

async def _handle_fetch_list(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    payload = task["payload"] or {}
    series_id: int = task["series_id"]
    study_id: int = task["study_id"]
    page: int = payload.get("page", 1)

    await _ensure_study_running(conn, study_id)

    cur = await conn.execute("SELECT autohome_id FROM series WHERE id=%s", (series_id,))
    row = await cur.fetchone()
    if not row:
        raise ValueError(f"series {series_id} 不存在")
    ah_id: int = row[0]

    # 全局限速等待（替代 AutohomeClient 内部的 sleep）
    await autohome_wait()
    async with AutohomeClient(interval_ms=0, jitter_ms=0) as ah:
        result = await ah.fetch_review_list_page(ah_id, page)

    items = result.get("list") or []
    total_pages = result.get("pagecount") or 1
    rowcount = result.get("rowcount") or 0

    await conn.execute(
        "UPDATE series SET review_count=%s, fetched_at=now() WHERE id=%s",
        (rowcount, series_id),
    )

    for item in items:
        show_id = item.get("showId") or item.get("show_id") or ""
        if not show_id:
            continue
        cur2 = await conn.execute("SELECT 1 FROM reviews WHERE show_id=%s", (show_id,))
        if await cur2.fetchone():
            continue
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
                series_id, show_id,
                item.get("specname"), item.get("syear"), item.get("posttime"),
                item.get("username"), item.get("isauth") == "1",
                item.get("distance"), item.get("buyprice"), item.get("boughtDate"),
                item.get("carOwnershipPeriod"),
                json.dumps(item.get("scoreList"), ensure_ascii=False) if item.get("scoreList") else None,
                item.get("helpfulcount"), item.get("viewcount"),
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

    if page < total_pages:
        await conn.execute(
            "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
            (study_id, series_id, "fetch_list", json.dumps({"page": page + 1})),
        )


async def _handle_fetch_detail(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    payload = task["payload"] or {}
    review_id: int = payload["review_id"]
    show_id: str = payload["show_id"]

    await autohome_wait()
    async with AutohomeClient(interval_ms=0, jitter_ms=0) as ah:
        raw_html, sections = await ah.fetch_review_detail(show_id)

    await conn.execute(
        "UPDATE reviews SET raw_html=%s, sections=%s, fetched_at=now() WHERE id=%s",
        (raw_html, json.dumps(sections, ensure_ascii=False), review_id),
    )
    # 边抓边抽
    await conn.execute(
        "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s) "
        "ON CONFLICT DO NOTHING",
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

    # LLM 全局并发控制
    async with llm_semaphore():
        experiences, error = await extract_review(
            review_id=review_id, sections=sections, meta=meta,
            model_cfg=role_cfg.primary,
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
    configure_sems(settings.params)

    handler = _HANDLERS.get(task["task_type"])
    if not handler:
        logger.warning("未知任务类型：%s", task["task_type"])
        return

    async with await aconnect() as conn:
        try:
            await handler(conn, task, settings)
            await _mark_done(conn, task["id"])
            await _update_study_status(conn, task["study_id"])
        except AutohomeBlocked as exc:
            # 风控拦截：记录错误但不消耗重试次数，等待后重试
            error_msg = str(exc)[:500]
            logger.warning("汽车之家风控拦截：%s，任务 %d 延后 120 秒重试", error_msg, task["id"])
            await conn.execute(
                "UPDATE tasks SET status='retry', last_error=%s, "
                "scheduled_at=now() + interval '120 seconds' WHERE id=%s",
                (error_msg, task["id"]),
            )
            await conn.execute(
                "UPDATE studies SET error_summary=%s, updated_at=now() WHERE id=%s",
                (f"汽车之家采集暂停：{error_msg}", task["study_id"]),
            )
        except Exception as exc:
            attempts = (task.get("attempts") or 0) + 1
            error_msg = f"{type(exc).__name__}: {exc}"[:500]
            logger.warning(
                "任务 %d (%s) 失败（第 %d 次）：%s",
                task["id"], task["task_type"], attempts, error_msg,
            )
            await _mark_failed(conn, task["id"], attempts, error_msg)
            await _update_study_status(conn, task["study_id"])


# ── 主循环 ────────────────────────────────────────────────────────────────────

async def _loop(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            async with await aconnect() as conn:
                task = await _claim_task(conn)
            if task:
                # 不 await，让多个任务并发（受信号量约束）
                asyncio.create_task(_run_one(task))
            else:
                await asyncio.sleep(POLL_INTERVAL)
        except Exception:
            logger.exception("worker 主循环异常，等待后继续")
            await asyncio.sleep(POLL_INTERVAL)


async def _heartbeat(stop: asyncio.Event) -> None:
    from app.worker.main import HEARTBEAT_DDL, HEARTBEAT_UPSERT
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
