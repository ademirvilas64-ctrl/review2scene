"""① ② 大模型网关：连通性、思考开关、JSON 模式、推理强度写法、截断识别、并发。

服务地址、Key、模型名由探测页临时填写，只用于本次探测：不存库、不写日志、不回显 Key。
"""

import asyncio
import copy
import json
import statistics
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field, SecretStr, field_validator

from app.probe import jobs

router = APIRouter()

PROMPT_PING = "只回复：连接正常"
PROMPT_REASON = "15 和 27 的最小公倍数是多少？只回答一个数字。"
PROMPT_JSON = '只返回这个 JSON 对象，不要输出其他内容：{"ok": true, "n": 3}'
PROMPT_LONG = "用 300 字介绍一下汽车口碑网站对买车的人有什么用。"


class LlmProbeIn(BaseModel):
    base_url: str
    api_key: SecretStr
    models: list[str] = Field(min_length=1, max_length=3)
    thinking_off: dict[str, Any] = Field(default_factory=lambda: {"thinking": {"type": "disabled"}})
    thinking_on: dict[str, Any] = Field(default_factory=lambda: {"thinking": {"type": "enabled"}})
    effort_variants: list[dict[str, Any]] = Field(
        default_factory=lambda: [{"reasoning_effort": "low"}, {"reasoning_effort": "high"}], max_length=6
    )
    concurrency: int = Field(default=6, ge=1, le=12)

    @field_validator("base_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("服务地址需以 http:// 或 https:// 开头")
        return value

    @field_validator("models")
    @classmethod
    def _check_models(cls, value: list[str]) -> list[str]:
        names = [v.strip() for v in value if v.strip()]
        if not names:
            raise ValueError("至少填写一个模型名")
        return names


def chat_endpoint(base_url: str) -> str:
    """服务地址可以只写域名、写到 /v1，或写全 /chat/completions。"""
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


def sanitize(text: str, secret: str) -> str:
    if secret:
        text = text.replace(secret, "***")
    return text[:400]


async def _chat(
    client: httpx.AsyncClient,
    endpoint: str,
    key: str,
    model: str,
    *,
    prompt: str,
    max_tokens: int,
    extra: dict[str, Any] | None = None,
    json_mode: bool = False,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if extra:
        payload = deep_merge(payload, extra)
    out: dict[str, Any] = {"http": None, "latency_ms": None}
    started = time.perf_counter()
    try:
        resp = await client.post(endpoint, json=payload, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        out["latency_ms"] = round((time.perf_counter() - started) * 1000)
        out["error"] = sanitize(f"{type(exc).__name__}: {exc}", key)
        return out
    out["latency_ms"] = round((time.perf_counter() - started) * 1000)
    out["http"] = resp.status_code
    if resp.status_code != 200:
        out["error"] = sanitize(resp.text, key)
        return out
    try:
        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
    except (ValueError, AttributeError, IndexError):
        out["error"] = sanitize(f"响应不是预期的 JSON：{resp.text}", key)
        return out
    content = message.get("content") or ""
    reasoning = message.get("reasoning_content") or message.get("reasoning") or ""
    usage = data.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    completion_tokens = usage.get("completion_tokens")
    out.update(
        finish_reason=choice.get("finish_reason"),
        content=content[:160],
        content_chars=len(content),
        reasoning_chars=len(reasoning),
        reasoning_tokens=details.get("reasoning_tokens"),
        completion_tokens=completion_tokens,
        prompt_tokens=usage.get("prompt_tokens"),
        tokens_per_s=(
            round(completion_tokens / (out["latency_ms"] / 1000), 1)
            if completion_tokens and out["latency_ms"]
            else None
        ),
        message_keys=sorted(message.keys()),
        model_echo=data.get("model"),
    )
    return out


def _thinking_used(r: dict[str, Any]) -> bool:
    return bool(r.get("reasoning_chars")) or bool(r.get("reasoning_tokens"))


def _thinking_amount(r: dict[str, Any]) -> str:
    if r.get("reasoning_tokens"):
        return f"思考 {r['reasoning_tokens']} token"
    return f"思考 {r.get('reasoning_chars') or 0} 字"


async def _list_models(client: httpx.AsyncClient, base_url: str, key: str) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        resp = await client.get(models_endpoint(base_url), headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        return {"case": "模型列表", "pass": False, "error": sanitize(f"{type(exc).__name__}: {exc}", key)}
    step: dict[str, Any] = {
        "case": "模型列表",
        "http": resp.status_code,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }
    if resp.status_code != 200:
        step.update(**{"pass": False, "error": sanitize(resp.text, key)})
        return step
    try:
        ids = [m.get("id") for m in resp.json().get("data", []) if isinstance(m, dict)]
    except (ValueError, AttributeError):
        ids = []
    step.update(**{"pass": bool(ids), "note": f"共 {len(ids)} 个模型", "models": ids[:200]})
    return step


async def _probe_model(job: jobs.Job, client: httpx.AsyncClient, req: LlmProbeIn, model: str) -> None:
    endpoint = chat_endpoint(req.base_url)
    key = req.api_key.get_secret_value()

    def add(case: str, result: dict[str, Any], passed: bool | None, note: str) -> None:
        job.add({"model": model, "case": case, "pass": passed, "note": note, **result})

    r = await _chat(client, endpoint, key, model, prompt=PROMPT_PING, max_tokens=2048)
    ok = r.get("http") == 200
    add("连通（不带思考参数）", r, ok and "正常" in (r.get("content") or ""),
        ("默认开启思考" if _thinking_used(r) else "默认不思考") if ok else "请求失败")
    if not ok:
        return

    r = await _chat(client, endpoint, key, model, prompt=PROMPT_PING, max_tokens=64, extra=req.thinking_off)
    add("关闭思考", r, r.get("http") == 200 and not _thinking_used(r),
        "无思考内容" if r.get("http") == 200 and not _thinking_used(r) else "仍有思考内容或请求失败")

    r = await _chat(client, endpoint, key, model, prompt=PROMPT_REASON, max_tokens=4096, extra=req.thinking_on)
    answer = "答案正确" if "135" in (r.get("content") or "") else "答案不对"
    add("开启思考", r, r.get("http") == 200 and _thinking_used(r), f"{answer}；{_thinking_amount(r)}")

    r = await _chat(client, endpoint, key, model, prompt=PROMPT_JSON, max_tokens=128, extra=req.thinking_off, json_mode=True)
    parsed_ok = False
    if r.get("http") == 200:
        try:
            parsed_ok = json.loads(r.get("content") or "").get("ok") is True
        except (ValueError, AttributeError):
            parsed_ok = False
    add("JSON 输出模式", r, parsed_ok, "可直接解析" if parsed_ok else "无法解析或网关拒绝 response_format")

    r = await _chat(client, endpoint, key, model, prompt=PROMPT_LONG, max_tokens=16, extra=req.thinking_off)
    add("截断识别", r, r.get("finish_reason") == "length", f"finish_reason={r.get('finish_reason')}")

    for variant in req.effort_variants:
        extra = deep_merge(req.thinking_on, variant)
        r = await _chat(client, endpoint, key, model, prompt=PROMPT_REASON, max_tokens=4096, extra=extra)
        accepted = r.get("http") == 200
        add(f"推理强度 {json.dumps(variant, ensure_ascii=False)}", r, accepted,
            _thinking_amount(r) if accepted else "网关不接受该参数")

    results = await asyncio.gather(*[
        _chat(client, endpoint, key, model, prompt=PROMPT_PING, max_tokens=64, extra=req.thinking_off)
        for _ in range(req.concurrency)
    ])
    statuses: dict[str, int] = {}
    for item in results:
        label = str(item.get("http") or "网络错误")
        statuses[label] = statuses.get(label, 0) + 1
    latencies = [item["latency_ms"] for item in results if item.get("latency_ms")]
    add(f"并发 {req.concurrency} 个请求", {
        "statuses": statuses,
        "latency_ms": round(statistics.median(latencies)) if latencies else None,
        "latency_max_ms": max(latencies) if latencies else None,
    }, statuses.get("200") == req.concurrency, "状态码分布：" + "，".join(f"{k}×{v}" for k, v in statuses.items()))


@router.post("/llm")
async def start_llm_probe(req: LlmProbeIn) -> dict:
    async def work(job: jobs.Job) -> None:
        timeout = httpx.Timeout(180.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            job.add(await _list_models(client, req.base_url, req.api_key.get_secret_value()))
            for model in req.models:
                await _probe_model(job, client, req, model)
        job.summary = {
            "endpoint": chat_endpoint(req.base_url),
            "passed": sum(1 for s in job.steps if s.get("pass") is True),
            "total": len(job.steps),
        }

    return jobs.start("llm", work).as_dict()
