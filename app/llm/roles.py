"""按角色调用模型（PLAN §8）：主模型失败切备用、JSON 残缺修复一次、结果缓存。

角色与设置页一致：extract 抽取、classify 分类与去重、theme_cell 主题与用车场景、
write_card 写卡、verify 校验。没单独配置的角色沿用"抽取"角色的模型。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable

from app.llm.client import BreakerOpen, LlmError, LlmRetryError, chat, make_cache_key
from app.llm.config import ModelConfig, RoleConfig, Settings

logger = logging.getLogger(__name__)


class RoleNotConfigured(RuntimeError):
    pass


class Truncated(Exception):
    """输出因 max_tokens 被截断（finish_reason=length）。调用方决定怎么拆分重试。"""


class BadOutput(ValueError):
    """输出不是合法 JSON，或没通过调用方的结构校验。"""


ROLE_NAMES = {
    "extract": "抽取",
    "classify": "分类与去重",
    "theme_cell": "主题与用车场景",
    "write_card": "写卡",
    "verify": "校验",
}


def resolve_role(settings: Settings, role: str) -> RoleConfig:
    rc = settings.roles.get(role)
    if rc and rc.primary:
        return rc
    base = settings.roles.get("extract")
    if base and base.primary:
        return RoleConfig(
            role=role, primary=base.primary, fallback=base.fallback,
            thinking=False, max_tokens=base.max_tokens, temperature=0.0,
        )
    raise RoleNotConfigured(f"未配置「{ROLE_NAMES.get(role, role)}」角色的模型，请先在设置页填写")


def parse_json_text(raw: str) -> Any:
    """从模型输出里取出 JSON：允许包在 ```json 代码块里，或前后带少量说明文字。"""
    text = (raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", text)
    if fenced:
        text = fenced.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start: end + 1])
        raise


@dataclass
class CallMeta:
    model: str
    cached: bool = False
    input_tokens: int | None = None
    output_tokens: int | None = None
    raw: str = ""


def _params_key(rc: RoleConfig, mc: ModelConfig) -> dict[str, Any]:
    extra = mc.thinking_on if rc.thinking else mc.thinking_off
    return {"thinking": rc.thinking, "extra": extra, "json": mc.json_mode, "temperature": rc.temperature}


async def _cache_get(key: str) -> Any | None:
    from app.db import aconnect

    async with await aconnect() as conn:
        cur = await conn.execute("SELECT result FROM llm_cache WHERE cache_key=%s", (key,))
        row = await cur.fetchone()
    return row[0] if row else None


async def _cache_put(key: str, role: str, prompt_version: str, model: str, result: Any) -> None:
    from app.db import aconnect

    async with await aconnect() as conn:
        await conn.execute(
            "INSERT INTO llm_cache (cache_key, role, prompt_version, model_name, result) "
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (cache_key) DO UPDATE SET result=EXCLUDED.result",
            (key, role, prompt_version, model, json.dumps(result, ensure_ascii=False)),
        )


def _truncated_msg(mc: ModelConfig, rc: RoleConfig, max_tokens: int) -> str:
    return (f"{mc.model_name} 的输出超过最大 token（{max_tokens}）被截断；"
            f"开着思考时思考内容也算在里面，可在设置页调大「{ROLE_NAMES.get(rc.role, rc.role)}」的最大 token")


async def _call_once(
    mc: ModelConfig, rc: RoleConfig, messages: list[dict[str, str]],
    max_tokens: int, semaphore: asyncio.Semaphore | None,
) -> tuple[Any, CallMeta]:
    kwargs = dict(
        max_tokens=max_tokens, temperature=rc.temperature, thinking=rc.thinking,
        thinking_on_params=mc.thinking_on, thinking_off_params=mc.thinking_off,
        json_mode=mc.json_mode, semaphore=semaphore,
    )
    resp = await chat(mc.service.base_url, mc.service.api_key, mc.model_name, messages, **kwargs)
    choice = (resp.get("choices") or [{}])[0]
    raw = (choice.get("message") or {}).get("content") or ""
    usage = resp.get("usage") or {}
    meta = CallMeta(mc.model_name, False, usage.get("prompt_tokens"), usage.get("completion_tokens"), raw)
    if choice.get("finish_reason") == "length":
        raise Truncated(_truncated_msg(mc, rc, max_tokens))
    try:
        return parse_json_text(raw), meta
    except (json.JSONDecodeError, ValueError):
        pass
    # JSON 残缺：把原输出给回模型，修一次
    repair = messages + [
        {"role": "assistant", "content": raw[:8000]},
        {"role": "user", "content": "上面的输出不是合法的 JSON。请只输出修正后的完整 JSON，不要任何解释。"},
    ]
    resp = await chat(mc.service.base_url, mc.service.api_key, mc.model_name, repair, **kwargs)
    choice = (resp.get("choices") or [{}])[0]
    raw2 = (choice.get("message") or {}).get("content") or ""
    if choice.get("finish_reason") == "length":
        raise Truncated(_truncated_msg(mc, rc, max_tokens))
    try:
        return parse_json_text(raw2), CallMeta(mc.model_name, False, meta.input_tokens, meta.output_tokens, raw2)
    except (json.JSONDecodeError, ValueError) as exc:
        raise BadOutput(f"{mc.model_name} 两次输出都不是合法 JSON") from exc


async def call_json(
    settings: Settings,
    role: str,
    messages: list[dict[str, str]],
    *,
    prompt_version: str,
    max_tokens: int | None = None,
    semaphore: asyncio.Semaphore | None = None,
    validate: Callable[[Any], None] | None = None,
    use_cache: bool = True,
) -> tuple[Any, CallMeta]:
    """调用角色的模型，返回解析后的 JSON。

    主模型出错（网关错误、熔断、JSON 修复后仍不合法、validate 抛 BadOutput）时换备用模型；
    Truncated 直接抛给调用方（换模型解决不了，要拆输入）。
    """
    rc = resolve_role(settings, role)
    models = [rc.primary]
    if rc.fallback and rc.fallback.id != rc.primary.id:
        models.append(rc.fallback)
    blob = json.dumps(messages, ensure_ascii=False)
    last: Exception = RoleNotConfigured("没有可用模型")
    for mc in models:
        assert mc is not None
        key = make_cache_key(mc.service.base_url, mc.model_name, _params_key(rc, mc), f"{role}:{prompt_version}", blob)
        if use_cache:
            hit = await _cache_get(key)
            if hit is not None:
                return hit, CallMeta(mc.model_name, cached=True)
        try:
            data, meta = await _call_once(mc, rc, messages, max_tokens or rc.max_tokens, semaphore)
            if validate:
                validate(data)
        except (LlmError, LlmRetryError, BreakerOpen, BadOutput) as exc:
            last = exc
            logger.warning("角色 %s 用 %s 调用失败：%s", role, mc.model_name, exc)
            continue
        if use_cache:
            await _cache_put(key, role, prompt_version, mc.model_name, data)
        return data, meta
    raise last
