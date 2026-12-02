"""模型调用层（PLAN §8）：断网、超时按网关抖动退避重试；Key / 地址不对立即报出；错误信息里不带 Key。"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.llm import client as llm

KEY = "sk-secret-1234567890"


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(llm, "BACKOFF_DELAYS", [0, 0, 0])
    llm._breaker.update(fails=0, opened_at=None)
    yield
    llm._breaker.update(fails=0, opened_at=None)


REAL_ASYNC_CLIENT = httpx.AsyncClient


def _gateway(monkeypatch, handler):
    monkeypatch.setattr(llm.httpx, "AsyncClient",
                        lambda **kw: REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kw))


def _call(base_url: str = "https://gw.example.com/v1", **kw):
    return asyncio.run(llm.chat(base_url, KEY, "flash", [{"role": "user", "content": "hi"}], max_tokens=50, **kw))


OK = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}


def test_network_errors_are_retried(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectError("connection refused")
        if len(calls) == 2:
            raise httpx.ReadTimeout("timed out")
        return httpx.Response(200, json=OK)

    _gateway(monkeypatch, handler)
    assert _call() == OK
    assert len(calls) == 3


def test_auth_error_is_not_retried_and_hides_key(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(401, text=f"invalid key {KEY}")

    _gateway(monkeypatch, handler)
    with pytest.raises(llm.LlmConfigError) as err:
        _call()
    assert len(calls) == 1
    assert "Key 不正确" in str(err.value) and KEY not in str(err.value)


def test_gateway_errors_give_up_after_backoff(monkeypatch):
    def handler(request):
        return httpx.Response(503, text=f"busy {KEY}")

    _gateway(monkeypatch, handler)
    with pytest.raises(llm.LlmRetryError) as err:
        _call()
    assert KEY not in str(err.value)


def test_endpoint_and_thinking_params(monkeypatch):
    seen = []

    def handler(request):
        seen.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json=OK)

    _gateway(monkeypatch, handler)
    _call("https://gw.example.com/api/openai", thinking=False, json_mode=True,
          thinking_off_params={"thinking": {"type": "disabled"}, "chat_template_kwargs": {"enable_thinking": False}})
    url, body = seen[0]
    # 与检测页同一套规则：带路径的地址直接接 /chat/completions
    assert url == "https://gw.example.com/api/openai/chat/completions"
    assert body["thinking"] == {"type": "disabled"}
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["response_format"] == {"type": "json_object"}
    assert llm.chat_endpoint("https://gw.example.com") == "https://gw.example.com/v1/chat/completions"
    assert llm.chat_endpoint("https://gw.example.com/v1/") == "https://gw.example.com/v1/chat/completions"


def test_rate_limit_429_backs_off_without_tripping_breaker(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, text="请求过于频繁") if len(calls) < 3 else httpx.Response(200, json=OK)

    _gateway(monkeypatch, handler)
    assert _call() == OK
    assert len(calls) == 3 and llm._breaker["fails"] == 0  # 429 不计入熔断


def test_rate_limiter_spaces_requests(monkeypatch):
    now = [0.0]
    slept = []

    async def fake_sleep(seconds):
        slept.append(round(seconds, 2))
        now[0] += seconds

    monkeypatch.setattr(llm.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(llm.asyncio, "sleep", fake_sleep)
    limiter = llm.RateLimiter(rpm=2, window=60)

    async def run():
        for _ in range(3):
            await limiter.acquire()
            now[0] += 1

    asyncio.run(run())
    assert slept == [58.01]  # 第 3 次要等到第 1 次满 60 秒
    assert asyncio.run(llm.RateLimiter(rpm=0).acquire()) is None  # 0 表示不限


def test_success_callback_runs_on_each_success(monkeypatch):
    """调用成功时调 on_success 回调（worker 用它清研究页上的"暂停"提示）；出错时不调，撤掉后不再调。"""
    calls = []
    _gateway(monkeypatch, lambda request: httpx.Response(200, json=OK))

    async def go():
        token = llm.on_success.set(lambda: calls.append("ok"))
        try:
            for _ in range(2):
                await llm.chat("https://gw.example.com/v1", KEY, "flash", [{"role": "user", "content": "hi"}], max_tokens=5)
        finally:
            llm.on_success.reset(token)
        await llm.chat("https://gw.example.com/v1", KEY, "flash", [{"role": "user", "content": "hi"}], max_tokens=5)

    asyncio.run(go())
    assert calls == ["ok", "ok"]

    _gateway(monkeypatch, lambda request: httpx.Response(401, json={"error": "bad key"}))

    async def fail():
        llm.on_success.set(lambda: calls.append("bad"))
        await llm.chat("https://gw.example.com/v1", KEY, "flash", [{"role": "user", "content": "hi"}], max_tokens=5)

    with pytest.raises(llm.LlmConfigError):
        asyncio.run(fail())
    assert calls == ["ok", "ok"]


def test_endpoint_helpers_merge_and_mask():
    assert llm.chat_endpoint("https://gw.example.com/v1/chat/completions") == "https://gw.example.com/v1/chat/completions"
    assert llm.models_endpoint("https://gw.example.com/v1") == "https://gw.example.com/v1/models"
    merged = llm.deep_merge({"thinking": {"type": "enabled"}}, {"thinking": {"budget_tokens": 512}, "x": 1})
    assert merged == {"thinking": {"type": "enabled", "budget_tokens": 512}, "x": 1}
    assert "sk-123" not in llm.sanitize("bad key sk-123 rejected", "sk-123")
