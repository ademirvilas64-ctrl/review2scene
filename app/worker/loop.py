"""Worker 主循环：汽车之家 / 小红书采集 → 体验抽取 → 主题与用车场景 → 要点归并 → 写卡 → 与场景库比对。

- 任务队列是 Postgres 任务表；领任务用一条 UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED)，
  多个 worker 实例同时领也不会领到同一个。
- 采集任务和模型任务各有并发上限，有空位才领新任务：采集受汽车之家全局间隔约束，多领没用；
  模型任务上限为 LLM 并发 × 2。两类分开领，抓取和抽取同时进行（边抓边抽）。
- 小红书的搜索、取详情另成一池，一次只跑一个（全员共用一个账号，跨进程还有一把锁，见 sources/xiaohongshu.py）；
  流程见 stages/xhs_collect.py。小红书停了（被拦、登录过期、额度用完）只结束这个研究的小红书任务，不延后、
  不算失败，原因写进 stage_notes.xhs，汽车之家照常出卡。
- 续跑：每个 worker 定时写心跳；worker 重启或心跳停了，它手里"进行中"的任务放回队列。
  本进程自己正在跑的任务不放：电脑休眠后容器时钟会跳一大截，醒来时连自己的心跳都显得过期，
  不排除的话同一个任务会跑两份（第二份在"与场景库比对"之后写完，会把比对结果冲掉）。
- 汽车之家风控、模型熔断、模型未配置：任务延后重试，不消耗重试次数（PLAN §8："暂停而不是放弃"），
  原因写到研究的 error_summary，进度页能看到。研究的任务做完一个就清掉；模型相关的暂停提示另外在重新接手的任务里
  第一次调模型成功时就清（写卡这种长任务要跑二三十分钟，等它做完的话，模型服务早恢复了页面还写着"暂停"）。
- 一个研究的抓取和抽取都停下后，依次推进各分析阶段，最后更新研究状态：
  出场景卡的研究（v4.14 及以前发起的）theme_cell → points → write_card → relate；
  出座舱 idea 的研究（v4.15 起新发起的）theme_cell → voices → points → write_idea → relate → overview（v4.17 研究概述）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import socket
import time
from datetime import datetime

import psycopg

from app.db import aconnect
from app.llm.client import BreakerOpen, LlmConfigError, on_success as llm_on_success
from app.llm.config import load as load_settings, param_int
from app.llm.roles import RoleNotConfigured
from app.scope import load_scope
from app.sources.autohome import AutohomeBlocked, AutohomeClient, purpose_names
from app.sources.xiaohongshu import XhsBusy, XhsStopped
from app.stages import xhs_collect
from app.stages.cards import run_write_cards
from app.stages.extract import PROMPT_VERSION as EXTRACT_VERSION, extract_review
from app.stages.ideas import run_write_ideas
from app.stages.overview import run_overview
from app.stages.points import run_points
from app.stages.relate import run_relate
from app.stages.theme_cell import run_theme_cell
from app.stages.voices import run_voices
from app.trash import purge_expired
from app.worker.semaphores import autohome_wait, configure as configure_sems, llm_semaphore

logger = logging.getLogger(__name__)

POLL_INTERVAL = 3
MAX_ATTEMPTS = 3
FETCH_INFLIGHT = 2
XHS_INFLIGHT = 1
REAP_EVERY = 30
PURGE_EVERY = 3600  # 每小时查一次有没有删了满 3 天的研究
HEARTBEAT_EVERY = 10
WORKER_ID = socket.gethostname()
_RUNNING: set[int] = set()  # 本进程正在跑的任务 id

# 模型相关的暂停提示：模型服务连续出错（熔断）、Key / 地址不对、角色没配。RoleNotConfigured 的文字以"未配置「…」角色"开头
BREAKER_NOTICE = "模型服务连续出错，暂停 1 分钟后自动继续"
MODEL_NOTICE_PREFIXES = ("模型服务", "未配置「")
_BACKGROUND: set[asyncio.Task] = set()  # 清提示的后台协程，留着引用免得被回收

FETCH_TYPES = ("fetch_list", "fetch_detail")
XHS_TYPES = xhs_collect.FETCH_TYPES
MODEL_TYPES = ("extract", "xhs_screen", "theme_cell", "voices", "points", "write_card", "write_idea", "relate", "overview")
STAGES = ("theme_cell", "voices", "points", "write_card", "write_idea", "relate", "overview")
# 各种研究依次推进的分析阶段（PLAN §6.9–§6.11 v4.15）
PIPELINES = {
    "cards": ("theme_cell", "points", "write_card", "relate"),
    "ideas": ("theme_cell", "voices", "points", "write_idea", "relate", "overview"),
}

HEARTBEAT_DDL = """
CREATE TABLE IF NOT EXISTS m0_heartbeat (
    worker text PRIMARY KEY,
    started_at timestamptz NOT NULL,
    beat_at timestamptz NOT NULL,
    beats bigint NOT NULL DEFAULT 1
)
"""
# started_at 跟着进程走：同一个 worker 重启后 started_at 变新，旧进程领走的任务就能认出来
HEARTBEAT_UPSERT = """
INSERT INTO m0_heartbeat (worker, started_at, beat_at) VALUES (%s, %s, now())
ON CONFLICT (worker) DO UPDATE
  SET beat_at = now(), started_at = EXCLUDED.started_at, beats = m0_heartbeat.beats + 1
"""


# ── 队列 ──────────────────────────────────────────────────────────────────────

async def _claim_task(conn: psycopg.AsyncConnection, types: tuple[str, ...]) -> dict | None:
    cur = await conn.execute(
        """
        UPDATE tasks SET status='running', started_at=now(), claimed_by=%s
        WHERE id = (
            SELECT id FROM tasks
            WHERE status IN ('pending', 'retry') AND scheduled_at <= now() AND task_type = ANY(%s)
              AND NOT EXISTS (SELECT 1 FROM studies s WHERE s.id = tasks.study_id AND s.deleted_at IS NOT NULL)
            ORDER BY CASE task_type WHEN 'fetch_list' THEN 1 ELSE 0 END, scheduled_at, id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        RETURNING id, study_id, series_id, task_type, payload, attempts
        """,
        (WORKER_ID, list(types)),
    )
    row = await cur.fetchone()
    if row is None:
        return None
    return dict(zip(["id", "study_id", "series_id", "task_type", "payload", "attempts"], row))


async def _reap_orphans(conn: psycopg.AsyncConnection) -> None:
    """把已经没人在跑的"进行中"任务放回队列：领它的 worker 重启了，或心跳停了超过 60 秒。本进程在跑的不算。"""
    cur = await conn.execute(
        """
        UPDATE tasks t SET status='retry', scheduled_at=now(), claimed_by=NULL
        WHERE t.status = 'running' AND NOT (t.id = ANY(%s)) AND (
            t.claimed_by IS NULL AND t.started_at < now() - interval '10 minutes'
            OR t.claimed_by IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM m0_heartbeat h
                WHERE h.worker = t.claimed_by AND h.beat_at > now() - interval '60 seconds'
                  AND h.started_at <= t.started_at
            )
        )
        RETURNING id
        """,
        (list(_RUNNING),),
    )
    reaped = await cur.fetchall()
    if reaped:
        logger.info("放回队列 %d 个中断的任务（worker 重启或失联）", len(reaped))


async def _mark_done(conn: psycopg.AsyncConnection, task_id: int) -> None:
    await conn.execute(
        "UPDATE tasks SET status='done', finished_at=now(), attempts=attempts+1, claimed_by=NULL WHERE id=%s",
        (task_id,),
    )


async def _mark_failed(conn: psycopg.AsyncConnection, task_id: int, attempts: int, error: str) -> None:
    status = "failed" if attempts >= MAX_ATTEMPTS else "retry"
    backoff = min(2 ** attempts * 2, 120)
    await conn.execute(
        "UPDATE tasks SET status=%s, last_error=%s, attempts=attempts+1, claimed_by=NULL, "
        "scheduled_at=now() + make_interval(secs=>%s), finished_at=CASE WHEN %s='failed' THEN now() ELSE NULL END "
        "WHERE id=%s",
        (status, error, backoff, status, task_id),
    )


async def _requeue(conn: psycopg.AsyncConnection, task: dict, seconds: int, error: str) -> None:
    """放回队列稍后再做，不消耗重试次数。"""
    await conn.execute(
        "UPDATE tasks SET status='retry', last_error=%s, claimed_by=NULL, "
        "scheduled_at=now() + make_interval(secs=>%s) WHERE id=%s",
        (error, seconds, task["id"]),
    )


async def _defer(conn: psycopg.AsyncConnection, task: dict, seconds: int, error: str, summary: str) -> None:
    """延后重试，不消耗重试次数；原因写到研究上。"""
    await _requeue(conn, task, seconds, error)
    await conn.execute(
        "UPDATE studies SET error_summary=%s, updated_at=now() WHERE id=%s", (summary, task["study_id"]),
    )


def config_notice(exc: Exception) -> str:
    return f"模型服务拒绝了请求（{str(exc)[:120]}），请到设置页检查后会自动继续"


def role_notice(exc: Exception) -> str:
    return f"{exc}（填好后会自动继续）"


def is_model_notice(summary: str | None) -> bool:
    return bool(summary) and summary.startswith(MODEL_NOTICE_PREFIXES)


async def _clear_notice(study_id: int, notice: str) -> None:
    """只清这一条：期间又换成了别的提示（比如汽车之家暂停）就不动。"""
    try:
        async with await aconnect() as conn:
            await conn.execute(
                "UPDATE studies SET error_summary=NULL WHERE id=%s AND error_summary=%s", (study_id, notice),
            )
        logger.info("研究 %d 的模型调用恢复了，清掉暂停提示", study_id)
    except Exception as exc:
        logger.warning("清暂停提示失败（任务做完时会再清）：%s", exc)


def _clear_on_first_success(study_id: int, notice: str):
    """给 llm_on_success 用的回调：这个任务里第一次调模型成功时清掉研究上的模型暂停提示，之后不再动。"""
    fired = False

    def callback() -> None:
        nonlocal fired
        if fired:
            return
        fired = True
        job = asyncio.get_running_loop().create_task(_clear_notice(study_id, notice))
        _BACKGROUND.add(job)
        job.add_done_callback(_BACKGROUND.discard)

    return callback


async def _advance(conn: psycopg.AsyncConnection, study_id: int) -> None:
    """研究的任务都停下后推进下一阶段；全部阶段结束后更新研究状态。"""
    cur = await conn.execute(
        """
        SELECT count(*) FILTER (WHERE status NOT IN ('done', 'failed')),
               count(*) FILTER (WHERE task_type = ANY(%s) AND status = 'failed')
        FROM tasks WHERE study_id = %s
        """,
        (list(STAGES), study_id),
    )
    active, stage_failed = await cur.fetchone()
    if active:
        return
    cur = await conn.execute("SELECT pipeline, deleted_at FROM studies WHERE id=%s", (study_id,))
    row = await cur.fetchone()
    if row and row[1] is not None:
        return  # 删掉的研究（v4.18）：正在跑的任务跑完就停，不往下推进
    stages = PIPELINES.get(row[0] if row else "cards", PIPELINES["cards"])
    cur = await conn.execute(
        "SELECT task_type, bool_or(status = 'done') FROM tasks WHERE study_id=%s AND task_type = ANY(%s) GROUP BY 1",
        (study_id, list(stages)),
    )
    seen = dict(await cur.fetchall())

    next_stage = None
    for i, stage in enumerate(stages):
        if stage not in seen:
            # 前一个阶段做完了（或这是第一个阶段）才推进；前一个阶段失败了就停在这里
            if i == 0 or seen.get(stages[i - 1]):
                next_stage = stage
            break
    if next_stage:
        await conn.execute(
            "INSERT INTO tasks (study_id, task_type, payload) VALUES (%s, %s, '{}') ON CONFLICT DO NOTHING",
            (study_id, next_stage),
        )
        logger.info("研究 %d → 推进 %s", study_id, next_stage)
        return

    cur = await conn.execute("SELECT card_count FROM studies WHERE id=%s", (study_id,))
    (card_count,) = await cur.fetchone()
    if stage_failed:
        status, summary = "failed", "分析阶段多次失败，详见进度页的失败任务"
    else:
        # 没有要点达到出卡门槛时卡数为 0，但主题总览照样有内容，不算出错；原因写在写卡阶段的说明里
        status, summary = "done", None
    await conn.execute(
        "UPDATE studies SET status=%s, error_summary=coalesce(%s, error_summary), updated_at=now() "
        "WHERE id=%s AND status IN ('pending', 'running')",
        (status, summary, study_id),
    )
    logger.info("研究 %d → %s（%d 张卡）", study_id, status, card_count)


# ── 任务处理器 ────────────────────────────────────────────────────────────────

async def _handle_fetch_list(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    payload = task["payload"] or {}
    series_id: int = task["series_id"]
    study_id: int = task["study_id"]
    page: int = payload.get("page", 1)

    await conn.execute(
        "UPDATE studies SET status='running', updated_at=now() WHERE id=%s AND status='pending'", (study_id,),
    )
    cur = await conn.execute("SELECT autohome_id FROM series WHERE id=%s", (series_id,))
    row = await cur.fetchone()
    if not row:
        raise ValueError(f"series {series_id} 不存在")

    scope = await load_scope(conn, study_id)

    await autohome_wait()
    async with AutohomeClient(interval_ms=0, jitter_ms=0) as ah:
        result = await ah.fetch_review_list_page(row[0], page)
    items = result.get("list") or []
    total_pages = result.get("pagecount") or 1
    await conn.execute(
        "UPDATE series SET review_count=%s, fetched_at=now() WHERE id=%s", (result.get("rowcount") or 0, series_id),
    )

    for item in items:
        show_id = item.get("showId") or item.get("show_id") or ""
        if not show_id:
            continue
        purposes = purpose_names(item)
        cur = await conn.execute(
            """
            INSERT INTO reviews
              (autohome_id, series_id, show_id, spec_name, syear, post_time, username, author_id, is_auth,
               distance, buy_price, bought_date, ownership_period, score_list, helpful_count, view_count, purposes)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (platform, show_id) DO UPDATE SET author_id = coalesce(reviews.author_id, EXCLUDED.author_id),
                                                purposes = coalesce(EXCLUDED.purposes, reviews.purposes)
            RETURNING id, raw_html IS NOT NULL, post_time
            """,
            (
                item.get("Koubeiid") or item.get("infoId") or 0, series_id, show_id,
                item.get("specname"), item.get("syear"), item.get("posttime"), item.get("username"),
                str(item["userid"]) if item.get("userid") else None, str(item.get("isauth")) == "1",
                item.get("distance"), item.get("buyprice"), item.get("boughtDate"), item.get("carOwnershipPeriod"),
                json.dumps(item.get("scoreList"), ensure_ascii=False) if item.get("scoreList") else None,
                item.get("helpfulcount"), item.get("viewcount"),
                json.dumps(purposes, ensure_ascii=False) if purposes is not None else None,
            ),
        )
        review_id, has_html, post_time = await cur.fetchone()
        # 时间范围外的只记列表信息，不抓详情、不抽取（PLAN §5.1）。列表不按时间排，所以仍要翻完
        if scope and not scope.contains(post_time):
            continue
        # 同一款车抓过的口碑大家共用：已有原文的只补抽取（换了 prompt 版本时），没有原文的才抓详情
        if has_html:
            cur = await conn.execute(
                "SELECT 1 FROM extractions WHERE review_id=%s AND prompt_version=%s AND result IS NOT NULL",
                (review_id, EXTRACT_VERSION),
            )
            if await cur.fetchone():
                continue
            task_type = "extract"
        else:
            task_type = "fetch_detail"
        await conn.execute(
            "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
            (study_id, series_id, task_type, json.dumps({"review_id": review_id, "show_id": show_id})),
        )

    if page < total_pages:
        await conn.execute(
            "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
            (study_id, series_id, "fetch_list", json.dumps({"page": page + 1})),
        )


async def _handle_fetch_detail(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    payload = task["payload"] or {}
    review_id: int = payload["review_id"]

    await autohome_wait()
    async with AutohomeClient(interval_ms=0, jitter_ms=0) as ah:
        raw_html, sections = await ah.fetch_review_detail(payload["show_id"])

    async with conn.transaction():
        await conn.execute(
            "UPDATE reviews SET raw_html=%s, fetched_at=now() WHERE id=%s", (raw_html, review_id),
        )
        await conn.execute("DELETE FROM review_sections WHERE review_id=%s", (review_id,))
        async with conn.cursor() as cur:
            await cur.executemany(
                "INSERT INTO review_sections (review_id, seq, name, score, note, body) VALUES (%s,%s,%s,%s,%s,%s)",
                [(review_id, seq, s["name"], s["score"], s["note"], s["body"]) for seq, s in enumerate(sections)],
            )
    if sections:  # 边抓边抽
        await conn.execute(
            "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
            (task["study_id"], task["series_id"], "extract", json.dumps({"review_id": review_id})),
        )


async def _handle_extract(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    review_id: int = (task["payload"] or {})["review_id"]
    cur = await conn.execute(
        "SELECT seq, name, score, note, body FROM review_sections WHERE review_id=%s ORDER BY seq", (review_id,),
    )
    sections = [dict(zip(["seq", "name", "score", "note", "body"], r)) for r in await cur.fetchall()]
    if not sections:
        raise ValueError(f"口碑 {review_id} 没有可解析的分段")
    cur = await conn.execute(
        "SELECT r.spec_name, r.syear, r.post_time, r.distance, r.buy_price, s.name, r.platform "
        "FROM reviews r JOIN series s ON s.id = r.series_id WHERE r.id=%s",
        (review_id,),
    )
    spec_name, syear, post_time, distance, buy_price, series_name, platform = await cur.fetchone()
    if platform == xhs_collect.PLATFORM:  # 小红书笔记没有款型、里程、价格
        meta = {"series": series_name, "post_time": str(post_time) if post_time else None}
    else:
        meta = {
            "series": series_name, "spec_name": spec_name, "syear": syear,
            "post_time": str(post_time) if post_time else None, "distance": distance, "buy_price": buy_price,
        }
    await extract_review(review_id=review_id, sections=sections, meta=meta, settings=settings,
                         semaphore=llm_semaphore(), platform=platform)


async def _handle_xhs_screen(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await xhs_collect.handle_screen(conn, task, settings, llm_semaphore())


async def _handle_theme_cell(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await run_theme_cell(task["study_id"], settings, llm_semaphore())


async def _handle_voices(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await run_voices(task["study_id"], settings, llm_semaphore())


async def _handle_points(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await run_points(task["study_id"], settings, llm_semaphore())


async def _handle_write_idea(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await run_write_ideas(task["study_id"], settings, llm_semaphore())


async def _handle_write_card(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await run_write_cards(task["study_id"], settings, llm_semaphore())


async def _handle_relate(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await run_relate(task["study_id"])


async def _handle_overview(conn: psycopg.AsyncConnection, task: dict, settings) -> None:
    await run_overview(task["study_id"], settings, llm_semaphore())


_HANDLERS = {
    "fetch_list": _handle_fetch_list,
    "fetch_detail": _handle_fetch_detail,
    "extract": _handle_extract,
    "xhs_search": xhs_collect.handle_search,
    "xhs_detail": xhs_collect.handle_detail,
    "xhs_screen": _handle_xhs_screen,
    "theme_cell": _handle_theme_cell,
    "voices": _handle_voices,
    "points": _handle_points,
    "write_card": _handle_write_card,
    "write_idea": _handle_write_idea,
    "relate": _handle_relate,
    "overview": _handle_overview,
}


async def _run_one(task: dict) -> None:
    _RUNNING.add(task["id"])
    try:
        await _run_task(task)
    finally:
        _RUNNING.discard(task["id"])


async def _run_task(task: dict) -> None:
    settings = await load_settings()
    configure_sems(settings.params)
    handler = _HANDLERS.get(task["task_type"])
    async with await aconnect() as conn:
        if not handler:
            await _mark_failed(conn, task["id"], MAX_ATTEMPTS, f"未知任务类型：{task['task_type']}")
            return
        # 研究上挂着模型暂停提示（多半是这个任务自己上次被延后时写的）：这次只要调模型成功一次就清掉。
        # 每个任务在自己的协程上下文里跑，设的回调只管这个任务（和它 gather 出去的子协程），跑完随任务一起丢掉
        cur = await conn.execute("SELECT error_summary FROM studies WHERE id=%s", (task["study_id"],))
        row = await cur.fetchone()
        if row and is_model_notice(row[0]):
            llm_on_success.set(_clear_on_first_success(task["study_id"], row[0]))
        try:
            await handler(conn, task, settings)
            await _mark_done(conn, task["id"])
            await conn.execute(
                "UPDATE studies SET error_summary=NULL WHERE id=%s AND error_summary IS NOT NULL AND status='running'",
                (task["study_id"],),
            )
        except AutohomeBlocked as exc:
            msg = str(exc)[:500]
            logger.warning("汽车之家风控拦截：%s，任务 %d 延后 120 秒重试", msg, task["id"])
            await _defer(conn, task, 120, msg, f"汽车之家采集暂停：{msg}")
        except XhsStopped as exc:
            msg = str(exc)[:500]
            logger.warning("研究 %d 的小红书采集停止：%s", task["study_id"], msg)
            await xhs_collect.stop_study(conn, task["study_id"], msg, task["id"])
        except XhsBusy as exc:
            await _requeue(conn, task, 30, str(exc)[:500])
        except BreakerOpen as exc:
            await _defer(conn, task, 60, str(exc)[:500], BREAKER_NOTICE)
        except RoleNotConfigured as exc:
            await _defer(conn, task, 60, str(exc)[:500], role_notice(exc))
        except LlmConfigError as exc:
            # Key、地址、模型名不对时重试没用：不耗重试次数，等管理员改好设置自动继续
            await _defer(conn, task, 60, str(exc)[:500], config_notice(exc))
        except Exception as exc:
            attempts = (task.get("attempts") or 0) + 1
            msg = f"{type(exc).__name__}: {exc}"[:500]
            logger.warning("任务 %d (%s) 失败（第 %d 次）：%s", task["id"], task["task_type"], attempts, msg)
            await _mark_failed(conn, task["id"], attempts, msg)
            if attempts >= MAX_ATTEMPTS and task["task_type"] in xhs_collect.TASK_TYPES:
                await xhs_collect.on_task_failed(conn, task, msg, settings)
        await _advance(conn, task["study_id"])


# ── 主循环 ────────────────────────────────────────────────────────────────────

async def _loop(stop: asyncio.Event) -> None:
    fetching: set[asyncio.Task] = set()
    modeling: set[asyncio.Task] = set()
    xhs_fetching: set[asyncio.Task] = set()
    last_reap = 0.0
    last_purge = 0.0
    while not stop.is_set():
        try:
            settings = await load_settings()
            configure_sems(settings.params)
            model_cap = max(4, 2 * param_int(settings.params, "llm_concurrency", 6))
            claimed = False
            async with await aconnect() as conn:
                if time.monotonic() - last_reap > REAP_EVERY:
                    await _reap_orphans(conn)
                    last_reap = time.monotonic()
                if time.monotonic() - last_purge > PURGE_EVERY:
                    await purge_expired(conn)  # 删了满 3 天的研究彻底删除（v4.18）
                    last_purge = time.monotonic()
                pools = ((modeling, model_cap, MODEL_TYPES), (fetching, FETCH_INFLIGHT, FETCH_TYPES),
                         (xhs_fetching, XHS_INFLIGHT, XHS_TYPES))
                for pool, cap, types in pools:
                    if len(pool) >= cap:
                        continue
                    task = await _claim_task(conn, types)
                    if task:
                        t = asyncio.create_task(_run_one(task))
                        pool.add(t)
                        t.add_done_callback(pool.discard)
                        claimed = True
            if not claimed:
                busy = fetching | modeling | xhs_fetching
                if busy:
                    await asyncio.wait(busy, timeout=POLL_INTERVAL, return_when=asyncio.FIRST_COMPLETED)
                else:
                    await asyncio.sleep(POLL_INTERVAL)
        except Exception:
            logger.exception("worker 主循环异常，等待后继续")
            await asyncio.sleep(POLL_INTERVAL)
    # 停机：给在跑的任务一点时间收尾；没做完的下次启动时会被放回队列
    pending = fetching | modeling | xhs_fetching
    if pending:
        await asyncio.wait(pending, timeout=20)


async def _heartbeat(stop: asyncio.Event, ready: asyncio.Event) -> None:
    started_at: datetime | None = None  # 进程启动时刻，取数据库时钟，和任务的 started_at 同一个钟
    while not stop.is_set():
        try:
            async with await aconnect() as conn:
                await conn.execute(HEARTBEAT_DDL)
                if started_at is None:
                    cur = await conn.execute("SELECT now()")
                    (started_at,) = await cur.fetchone()
                await conn.execute(HEARTBEAT_UPSERT, (WORKER_ID, started_at))
            ready.set()
        except Exception:
            logger.warning("写心跳失败", exc_info=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=HEARTBEAT_EVERY)
        except asyncio.TimeoutError:
            pass


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    async def main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        # 第一次心跳写成功后才领任务：清理中断任务时靠心跳里的启动时刻区分新旧进程
        ready = asyncio.Event()
        hb = asyncio.create_task(_heartbeat(stop, ready))
        await ready.wait()
        await _loop(stop)
        await hb

    asyncio.run(main())
