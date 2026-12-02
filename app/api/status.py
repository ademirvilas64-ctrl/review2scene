"""运行状态（PLAN §8.1 v4.16，原「平台检测」页）：模型、汽车之家、小红书、数据库、任务、服务器。

GET 所有人可看，只读、不含任何 Key，也不发外部请求；POST /check 凭管理员口令重新检测：
测一遍各启用模型（结果记进 model_checks），再访问一次汽车之家（被拦就停，不绕过）。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app import __version__
from app.api.health import STARTED
from app.api.settings import AdminDep, record_model_check, run_model_test
from app.db import aconnect
from app.sources.autohome import AutohomeBlocked, AutohomeClient
from app.sources.xiaohongshu import account_snapshot

logger = logging.getLogger(__name__)
router = APIRouter()


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def _mib(value: str | None) -> float | None:
    if value is None or not value.isdigit() or int(value) >= 2**60:  # cgroup v1 的"无上限"是一个极大值
        return None
    return round(int(value) / 2**20, 1)


def cgroup_limits() -> dict[str, Any]:
    """容器看到的 CPU、内存上限和当前内存占用；不在容器里时都是空。"""
    if Path("/sys/fs/cgroup/cgroup.controllers").exists():  # cgroup v2
        cpu_max = (_read("/sys/fs/cgroup/cpu.max") or "max").split()
        mem_max = _read("/sys/fs/cgroup/memory.max")
        return {
            "cpu_limit": None if cpu_max[0] == "max" else round(int(cpu_max[0]) / int(cpu_max[1]), 2),
            "memory_limit_mib": None if mem_max == "max" else _mib(mem_max),
            "memory_current_mib": _mib(_read("/sys/fs/cgroup/memory.current")),
        }
    quota = _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    period = _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    cpus = None
    if quota and period and quota.lstrip("-").isdigit() and period.isdigit() and int(quota) > 0:
        cpus = round(int(quota) / int(period), 2)
    return {
        "cpu_limit": cpus,
        "memory_limit_mib": _mib(_read("/sys/fs/cgroup/memory/memory.limit_in_bytes")),
        "memory_current_mib": _mib(_read("/sys/fs/cgroup/memory/memory.usage_in_bytes")),
    }


async def _models(conn) -> dict[str, Any]:
    cur = await conn.execute(
        """
        SELECT m.id, m.model_name, s.name, c.ok, c.note, c.checked_at,
               greatest(
                 (SELECT max(l.created_at) FROM llm_cache l WHERE l.model_name = m.model_name),
                 (SELECT max(e.created_at) FROM extractions e WHERE e.model_config_id = m.id AND e.result IS NOT NULL))
        FROM model_configs m JOIN model_services s ON s.id = m.service_id
        LEFT JOIN model_checks c ON c.model_id = m.id
        WHERE m.is_active AND s.is_active ORDER BY m.id
        """
    )
    items = [
        {"id": mid, "name": name, "service": service,
         "check": None if ok is None else {"ok": ok, "note": note, "at": at},
         "last_success": last}
        for mid, name, service, ok, note, at, last in await cur.fetchall()
    ]
    cur = await conn.execute("SELECT fails, opened_at FROM breaker_state WHERE key = 'llm'")
    row = await cur.fetchone()
    paused = bool(row and row[1] is not None)
    return {"items": items, "paused": paused}


async def _autohome(conn) -> dict[str, Any]:
    cur = await conn.execute("SELECT max(fetched_at) FROM reviews WHERE platform = 'autohome'")
    (last,) = await cur.fetchone()
    cur = await conn.execute(
        """
        SELECT count(*), (
          SELECT last_error FROM tasks WHERE task_type IN ('fetch_list', 'fetch_detail') AND status = 'failed'
            AND finished_at > now() - interval '1 day' ORDER BY finished_at DESC LIMIT 1)
        FROM tasks
        WHERE task_type IN ('fetch_list', 'fetch_detail') AND status = 'failed' AND finished_at > now() - interval '1 day'
        """
    )
    failed, error = await cur.fetchone()
    return {"last_fetch": last, "failed_today": failed, "last_error": error}


async def _tasks(conn) -> dict[str, Any]:
    cur = await conn.execute("SELECT count(*) FROM studies WHERE status IN ('pending', 'running') AND deleted_at IS NULL")
    (studies,) = await cur.fetchone()
    cur = await conn.execute(
        "SELECT count(*) FILTER (WHERE status = 'running'), count(*) FILTER (WHERE status IN ('pending', 'retry')) "
        "FROM tasks WHERE status IN ('pending', 'retry', 'running')"
    )
    running, queued = await cur.fetchone()
    return {"studies": studies, "running": running, "queued": queued}


@router.get("")
async def status() -> dict:
    server = {"version": __version__, "uptime_s": round(time.time() - STARTED), **cgroup_limits()}
    try:
        async with await aconnect() as conn:
            return {
                "db": "ok", "server": server, "models": await _models(conn), "autohome": await _autohome(conn),
                "xiaohongshu": await account_snapshot(conn), "tasks": await _tasks(conn),
            }
    except Exception:  # noqa: BLE001  数据库连不上时其余几项也查不了，只报这一条
        logger.exception("运行状态查询失败")
        return {"db": "error", "server": server}


@router.post("/check", dependencies=[AdminDep])
async def check() -> dict:
    """重新检测：各启用模型测一次连接，汽车之家查一次口碑数（用最近研究过的一款车）。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT m.id FROM model_configs m JOIN model_services s ON s.id = m.service_id "
            "WHERE m.is_active AND s.is_active ORDER BY m.id"
        )
        model_ids = [r[0] for r in await cur.fetchall()]
        cur = await conn.execute("SELECT series_ids[1] FROM studies WHERE deleted_at IS NULL ORDER BY created_at DESC LIMIT 1")
        row = await cur.fetchone()
    for mid in model_ids:
        try:
            result = await run_model_test(mid)
            checks = result["checks"]
        except HTTPException as exc:
            checks = [{"name": "连通", "pass": False, "note": str(exc.detail)}]
        await record_model_check(mid, checks)

    autohome: dict[str, Any] = {"ok": None, "note": "还没有研究过的车，没法试"}
    if row and row[0]:
        started = time.perf_counter()
        try:
            async with AutohomeClient(interval_ms=0, jitter_ms=0, max_retries=1) as ah:
                count = await ah.series_review_count(row[0])
            autohome = {"ok": True, "note": f"能访问，耗时 {round((time.perf_counter() - started) * 1000)} ms（口碑数 {count}）"}
        except AutohomeBlocked as exc:
            logger.warning("运行状态检测时被汽车之家拦截，停止：%s", exc)
            autohome = {"ok": False, "note": "被汽车之家拦截了（验证码或安全页），先别发起新研究，过一阵再试"}
        except Exception as exc:  # noqa: BLE001
            autohome = {"ok": False, "note": f"访问不了：{type(exc).__name__}"}
    return {**(await status()), "autohome_check": autohome}
