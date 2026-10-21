"""耗时探测放到后台任务里跑，前端轮询结果，避免网关超时。

任务只存在当前进程内存里（M0 只有一个 web 实例），重启即丢。
"""

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)
router = APIRouter()

_MAX_JOBS = 30


@dataclass
class Job:
    id: str
    kind: str
    status: str = "running"  # running | done | error
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def add(self, step: dict[str, Any]) -> None:
        self.steps.append(step)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_s": round((self.finished_at or time.time()) - self.started_at, 1),
            "steps": self.steps,
            "summary": self.summary,
            "error": self.error,
        }


_jobs: OrderedDict[str, Job] = OrderedDict()
_tasks: set[asyncio.Task] = set()


def running(kind: str) -> Job | None:
    return next((j for j in _jobs.values() if j.kind == kind and j.status == "running"), None)


def start(kind: str, work: Callable[[Job], Awaitable[None]]) -> Job:
    job = Job(id=uuid.uuid4().hex[:12], kind=kind)
    _jobs[job.id] = job
    while len(_jobs) > _MAX_JOBS:
        _jobs.popitem(last=False)

    async def runner() -> None:
        try:
            await work(job)
            job.status = "done"
        except Exception as exc:  # 探测失败要把原因带回页面，而不是吞掉
            logger.exception("探测任务 %s 失败", kind)
            job.status = "error"
            job.error = f"{type(exc).__name__}: {exc}"[:500]
        finally:
            job.finished_at = time.time()

    task = asyncio.create_task(runner())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job


@router.get("/jobs")
async def list_jobs() -> list[dict]:
    """最近的检测任务（新的在前）。结果里不含 API Key。"""
    return [job.as_dict() for job in reversed(_jobs.values())]


@router.get("/jobs/{job_id}")
async def get_job(job_id: str) -> dict:
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在（服务可能已重启）")
    return job.as_dict()
