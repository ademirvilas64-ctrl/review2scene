"""LLM 客户端：单次调用、退避重试、熔断、缓存。

熔断状态存在 Postgres（全局共享，多个 worker 实例共用），不用 Redis。
缓存键 = sha256(服务地址 + 模型名 + 关键参数 + prompt 版本 + 输入文本)。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any

import httpx

from app.db import aconnect

logger = logging.getLogger(__name__)

# 熔断参数（可后期移到 run_params）
BREAKER_FAIL_THRESHOLD = 5      # 连续失败次数触发熔断
BREAKER_OPEN_SECONDS   = 60     # 打开持续时间（秒）
BREAKER_HALF_OPEN_AT   = 55     # 打开多久后进入半开探测（秒）

# 退避参数
BACKOFF_DELAYS = [2, 4, 8, 16, 32, 60]  # 秒


class LlmError(Exception):
    """不可重试的错误（400、解析失败等）。"""


class LlmRetryError(Exception):
    """可重试的错误（429、5xx、网络错误）。"""


class BreakerOpen(Exception):
    """熔断器打开，拒绝请求。"""


# ── 熔断状态（进程内，辅以 db 做跨实例同步，M2 实现） ──────────────────────
_breaker: dict[str, Any] = {"fails": 0, "opened_at": None}


def _breaker_check() -> None:
    if _breaker["opened_at"] is None:
        return
    elapsed = time.monotonic() - _breaker["opened_at"]
    if elapsed < BREAKER_HALF_OPEN_AT:
        raise BreakerOpen(f"熔断中，剩余 {BREAKER_OPEN_SECONDS - elapsed:.0f}s")
    # 半开：允许一次探测


def _breaker_record_fail() -> None:
    _breaker["fails"] += 1
    if _breaker["fails"] >= BREAKER_FAIL_THRESHOLD:
        _breaker["opened_at"] = time.monotonic()
        logger.warning("LLM 熔断器打开（连续失败 %d 次）", _breaker["fails"])


def _breaker_record_ok() -> None:
    _breaker["fails"] = 0
    _breaker["opened_at"] = None


# ── 内部单次请求 ────────────────────────────────────────────────────────────

async def _single_request(
    client: httpx.AsyncClient,
    base_url: str,
    api_key: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    endpoint = base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        sep = "" if endpoint.endswith("/") else "/"
        endpoint = endpoint + sep + ("chat/completions" if endpoint.endswith("v1") else "v1/chat/completions")
    resp = await client.post(
        endpoint,
        json=payload,
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=180.0,
    )
    if resp.status_code == 400:
        raise LlmError(f"400: {resp.text[:300]}")
    if resp.status_code in (429, 500, 502, 503, 504):
        raise LlmRetryError(f"{resp.status_code}: {resp.text[:200]}")
    if resp.status_code != 200:
        raise LlmError(f"{resp.status_code}: {resp.text[:300]}")
    try:
        return resp.json()
    except ValueError as exc:
        raise LlmError(f"响应不是 JSON：{resp.text[:200]}") from exc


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
    prompt_version: str = "1",
    cache_key_prefix: str = "",
) -> dict[str, Any]:
    """发出一次对话请求，含退避重试和熔断。返回整个 API 响应。"""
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
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(payload.get(k), dict):
            payload[k] = {**payload[k], **v}
        else:
            payload[k] = v

    async with httpx.AsyncClient() as client:
        last_err: Exception = LlmRetryError("未知错误")
        for attempt, delay in enumerate([0] + BACKOFF_DELAYS, 0):
            if delay:
                await asyncio.sleep(delay)
            try:
                data = await _single_request(client, base_url, api_key, payload)
                _breaker_record_ok()
                return data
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


async def get_cached(cache_key: str) -> dict[str, Any] | None:
    """返回缓存的 result（experiences 列表），没有则返回 None。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT result FROM extractions WHERE cache_key = %s AND result IS NOT NULL",
            (cache_key,),
        )
        row = await cur.fetchone()
    return row[0] if row else None


async def save_extraction(
    *,
    review_id: int,
    model_config_id: int | None,
    prompt_version: str,
    cache_key: str,
    result: Any,
    raw_output: str,
    finish_reason: str,
    input_tokens: int | None,
    output_tokens: int | None,
    latency_ms: int,
    error: str | None = None,
) -> int:
    async with await aconnect() as conn:
        cur = await conn.execute(
            """
            INSERT INTO extractions
              (review_id, model_config_id, prompt_version, cache_key,
               result, raw_output, finish_reason, input_tokens, output_tokens,
               latency_ms, error)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (cache_key) DO UPDATE
              SET result=EXCLUDED.result, error=EXCLUDED.error, latency_ms=EXCLUDED.latency_ms
            RETURNING id
            """,
            (
                review_id, model_config_id, prompt_version, cache_key,
                json.dumps(result, ensure_ascii=False) if result else None,
                raw_output, finish_reason, input_tokens, output_tokens,
                latency_ms, error,
            ),
        )
        row = await cur.fetchone()
    return row[0]
