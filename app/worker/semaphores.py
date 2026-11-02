"""全局限速：LLM 并发信号量与每分钟请求上限 + 汽车之家全局间隔锁。

从数据库 run_params 读取配置，进程内单例，多 worker 实例各自维护（M2 阶段已够用）。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.llm.client import set_rpm
from app.llm.config import param_int


class _GlobalSemaphores:
    """懒加载单例，首次调用时按 run_params 初始化。"""

    def __init__(self) -> None:
        self._llm: asyncio.Semaphore | None = None
        self._ah_lock: asyncio.Lock = asyncio.Lock()
        self._ah_next_allowed: float = 0.0
        self._llm_concurrency: int = 6
        self._ah_interval_ms: int = 1500
        self._ah_jitter_ms: int = 500

    def configure(self, params: dict[str, str]) -> None:
        new_concurrency = param_int(params, "llm_concurrency", 6)
        if self._llm is None or new_concurrency != self._llm_concurrency:
            self._llm_concurrency = new_concurrency
            self._llm = asyncio.Semaphore(new_concurrency)
        set_rpm(param_int(params, "llm_rpm", 0))
        self._ah_interval_ms = param_int(params, "autohome_interval_ms", 1500)
        self._ah_jitter_ms = param_int(params, "autohome_interval_jitter", 500)

    @property
    def llm(self) -> asyncio.Semaphore:
        if self._llm is None:
            self._llm = asyncio.Semaphore(self._llm_concurrency)
        return self._llm

    async def autohome_wait(self) -> None:
        """全局单点限速：确保所有 worker 合并后满足间隔要求。"""
        import random
        async with self._ah_lock:
            now = time.monotonic()
            wait = self._ah_next_allowed - now
            if wait > 0:
                await asyncio.sleep(wait)
            jitter = random.randint(0, self._ah_jitter_ms) / 1000
            self._ah_next_allowed = time.monotonic() + self._ah_interval_ms / 1000 + jitter


_sems = _GlobalSemaphores()


def configure(params: dict[str, str]) -> None:
    _sems.configure(params)


def llm_semaphore() -> asyncio.Semaphore:
    return _sems.llm


async def autohome_wait() -> None:
    await _sems.autohome_wait()
