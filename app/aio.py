"""异步小工具。"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Iterable


async def gather_limited(coros: Iterable[Awaitable[Any]], limit: int, *, return_exceptions: bool = False) -> list[Any]:
    """像 asyncio.gather，但同一时刻最多运行 limit 个。

    阶段里一次要发上百个模型请求时用它：请求本身有全局 LLM 信号量限流，
    这里再限住同时在跑的协程数，免得每个协程各开一个数据库连接（读写缓存）把连接数撑爆。
    """
    sem = asyncio.Semaphore(max(1, limit))

    async def run(coro: Awaitable[Any]) -> Any:
        async with sem:
            return await coro

    return await asyncio.gather(*(run(c) for c in coros), return_exceptions=return_exceptions)
