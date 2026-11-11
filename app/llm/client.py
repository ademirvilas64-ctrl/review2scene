"""LLM 客户端：单次调用、退避重试、熔断、缓存。

熔断状态持久化到 Postgres（全局共享，多个 worker 实例共用）。
M2 新增：数据库熔断持久化，进程内状态只作快速路径缓存。
缓存键 = sha256(服务地址 + 模型名 + 关键参数 + prompt 版本 + 输入文本)，缓存表见 extract.py（抽取）和 roles.py（其他角色）。
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import time
from contextvars import ContextVar
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

BREAKER_FAIL_THRESHOLD = 5
BREAKER_OPEN_SECONDS   = 60
BREAKER_HALF_OPEN_AT   = 55
BACKOFF_DELAYS = [2, 4, 8, 16, 32, 60]


class LlmError(Exception):
    """不可重试的错误（400、解析失败等）。"""


class LlmConfigError(LlmError):
    """地址、Key 或模型名有误（401 / 403 / 404）：重试没用，要管理员到设置页改。"""


class LlmRetryError(Exception):
    """可重试的错误（429、5xx、网络错误）。"""


class LlmRateLimited(LlmRetryError):
    """429：网关限流。服务本身没坏，只退避重试，不计入熔断（PLAN §8 v4.8）。"""


class BreakerOpen(Exception):
    """熔断器打开，拒绝请求。"""


# 调用成功时的回调：worker 用它在模型服务恢复后当场清掉研究页上的"暂停"提示，不用等整个任务跑完。
# 按协程上下文传（任务里 gather 出去的子协程也能拿到），不同任务互不影响。
on_success: ContextVar[Callable[[], None] | None] = ContextVar("llm_on_success", default=None)


# ── 进程内快速路径（M2：持久化由 _db_breaker_* 完成） ──────────────────────
_breaker: dict[str, Any] = {"fails": 0, "opened_at": None}


def _breaker_check() -> None:
    if _breaker["opened_at"] is None:
        return
    elapsed = time.monotonic() - _breaker["opened_at"]
    if elapsed < BREAKER_HALF_OPEN_AT:
        raise BreakerOpen(f"熔断中，剩余 {BREAKER_OPEN_SECONDS - elapsed:.0f}s")


def _breaker_record_fail() -> None:
    _breaker["fails"] += 1
    if _breaker["fails"] >= BREAKER_FAIL_THRESHOLD:
        _breaker["opened_at"] = time.monotonic()
        logger.warning("LLM 熔断器打开（连续失败 %d 次）", _breaker["fails"])
        # 异步持久化（fire-and-forget；不 await 以免阻塞调用路径）
        try:
            asyncio.get_event_loop().create_task(_db_breaker_open())
        except RuntimeError:
            pass


def _breaker_record_ok() -> None:
    _breaker["fails"] = 0
    _breaker["opened_at"] = None
    try:
        asyncio.get_event_loop().create_task(_db_breaker_close())
    except RuntimeError:
        pass


async def _db_breaker_open() -> None:
    try:
        from app.db import aconnect
        async with await aconnect() as conn:
            await conn.execute(
                "UPDATE breaker_state SET fails=%s, opened_at=now(), updated_at=now() WHERE key='llm'",
                (_breaker["fails"],),
            )
    except Exception:
        pass  # 持久化失败不影响请求路径


async def _db_breaker_close() -> None:
    try:
        from app.db import aconnect
        async with await aconnect() as conn:
            await conn.execute(
                "UPDATE breaker_state SET fails=0, opened_at=NULL, updated_at=now() WHERE key='llm'",
            )
    except Exception:
        pass


# ── 每分钟请求上限（PLAN §8 v4.8） ─────────────────────────────────────────
# llm-center 每个 Key 每分钟最多 50 次，超了返回 429。按设置页的 llm_rpm 排队发请求，进程内生效
# （worker 只有一个进程；多实例时各自限流，要把上限按实例数分摊）。

class RateLimiter:
    """滑动窗口：任意 60 秒内最多 rpm 次。rpm ≤ 0 表示不限。"""

    def __init__(self, rpm: int = 0, window: float = 60.0) -> None:
        self.rpm = rpm
        self.window = window
        self._sent: list[float] = []
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        if self.rpm <= 0:
            return
        async with self._lock:
            while True:
                now = time.monotonic()
                self._sent = [t for t in self._sent if now - t < self.window]
                if len(self._sent) < self.rpm:
                    self._sent.append(now)
                    return
                await asyncio.sleep(self.window - (now - self._sent[0]) + 0.01)


_limiter = RateLimiter()


def set_rpm(rpm: int) -> None:
    _limiter.rpm = rpm


# ── 地址与参数 ──────────────────────────────────────────────────────────────

def chat_endpoint(base_url: str) -> str:
    """服务地址可以只写域名、写到 /v1，或写全 /chat/completions（设置页、检测页、worker 共用）。"""
    base = base_url.strip().rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    path = urlparse(base).path.rstrip("/")
    return f"{base}/v1/chat/completions" if not path else f"{base}/chat/completions"


def models_endpoint(base_url: str) -> str:
    return chat_endpoint(base_url)[: -len("/chat/completions")] + "/models"


def deep_merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def sanitize(text: str, secret: str, limit: int = 300) -> str:
    """错误信息会进日志和研究页：网关有时把 Key 原样回显，先抹掉。"""
    if secret:
        text = text.replace(secret, "***")
    return text[:limit]


CONFIG_HINTS = {
    401: "Key 不正确或已失效",
    403: "这个 Key 没有调用该模型的权限",
    404: "地址或模型名不对",
}


# ── 内部单次请求 ────────────────────────────────────────────────────────────

async def _single_request(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    try:
        resp = await client.post(
            chat_endpoint(base_url),
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=180.0,
        )
    except httpx.TransportError as exc:
        # 连接失败、超时、连接被断开：按网关抖动处理，退避重试（PLAN §8）
        raise LlmRetryError(sanitize(f"{type(exc).__name__}: {exc}", api_key)) from None
    status = resp.status_code
    if status in CONFIG_HINTS:
        raise LlmConfigError(f"{status} {CONFIG_HINTS[status]}：{sanitize(resp.text, api_key, 200)}")
    if status == 400:
        raise LlmError(f"400: {sanitize(resp.text, api_key)}")
    if status == 429:
        raise LlmRateLimited(f"429: {sanitize(resp.text, api_key, 200)}")
    if status == 408 or status >= 500:
        raise LlmRetryError(f"{status}: {sanitize(resp.text, api_key, 200)}")
    if status != 200:
        raise LlmError(f"{status}: {sanitize(resp.text, api_key)}")
    try:
        return resp.json()
    except ValueError as exc:
        raise LlmError(f"响应不是 JSON：{sanitize(resp.text, api_key, 200)}") from exc


# ── 公开接口 ─────────────────────────────────────────────────────────────────

async def chat(
    base_url: str,
    api_key: str,
    model_name: str,
    messages: list[dict[str, str]],
    *,
    max_tokens: int,
    temperature: float = 0.0,
    thinking: bool = False,
    thinking_on_params: dict[str, Any] | None = None,
    thinking_off_params: dict[str, Any] | None = None,
    json_mode: bool = False,
    semaphore: asyncio.Semaphore | None = None,
) -> dict[str, Any]:
    """发出一次对话请求，含退避重试、熔断和可选并发信号量。"""
    _breaker_check()

    payload: dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    extra = (thinking_on_params or {}) if thinking else (thinking_off_params or {})
    payload = deep_merge(payload, extra)

    async with httpx.AsyncClient() as client:
        last_err: Exception = LlmRetryError("未知错误")
        for attempt, delay in enumerate([0] + BACKOFF_DELAYS, 0):
            if delay:
                await asyncio.sleep(delay)
            try:
                if semaphore:
                    async with semaphore:
                        await _limiter.acquire()
                        data = await _single_request(client, base_url, api_key, payload)
                else:
                    await _limiter.acquire()
                    data = await _single_request(client, base_url, api_key, payload)
                _breaker_record_ok()
                callback = on_success.get()
                if callback:
                    callback()
                return data
            except LlmRateLimited as exc:
                last_err = exc
                logger.warning("LLM 网关限流（第 %d 次），退避后重试：%s", attempt + 1, exc)
            except LlmRetryError as exc:
                last_err = exc
                _breaker_record_fail()
                logger.warning("LLM 可重试错误（第 %d 次）：%s", attempt + 1, exc)
                try:
                    _breaker_check()
                except BreakerOpen:
                    raise
            except LlmError:
                raise
        raise last_err


def make_cache_key(
    base_url: str,
    model_name: str,
    extra_params: dict[str, Any],
    prompt_version: str,
    input_text: str,
) -> str:
    blob = json.dumps(
        [base_url, model_name, extra_params, prompt_version, input_text],
        ensure_ascii=False, sort_keys=True,
    )
    return hashlib.sha256(blob.encode()).hexdigest()
