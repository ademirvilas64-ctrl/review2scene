"""模型配置：从数据库读取，缓存在进程内存里（TTL 60 秒）。

所有与 LLM 调用相关的设置都从这里拿，程序里不写死任何模型名或服务地址。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import psycopg

from app.db import aconnect
from app.llm.crypto import decrypt

_CACHE: dict[str, Any] = {}
_CACHE_AT: float = 0.0
_CACHE_TTL = 60.0


@dataclass
class ModelService:
    id: int
    name: str
    base_url: str
    api_key: str  # 解密后的明文，只在内存里


@dataclass
class ModelConfig:
    id: int
    service: ModelService
    model_name: str
    thinking_on: dict[str, Any]
    thinking_off: dict[str, Any]
    json_mode: bool


@dataclass
class RoleConfig:
    role: str
    primary: ModelConfig | None = None
    fallback: ModelConfig | None = None
    thinking: bool = False
    max_tokens: int = 4096
    temperature: float = 0.0


@dataclass
class Settings:
    services: dict[int, ModelService] = field(default_factory=dict)
    models: dict[int, ModelConfig] = field(default_factory=dict)
    roles: dict[str, RoleConfig] = field(default_factory=dict)
    params: dict[str, str] = field(default_factory=dict)


async def load() -> Settings:
    global _CACHE, _CACHE_AT
    now = time.monotonic()
    if _CACHE and now - _CACHE_AT < _CACHE_TTL:
        return _CACHE["settings"]  # type: ignore[return-value]

    async with await aconnect() as conn:
        settings = Settings()

        cur = await conn.execute(
            "SELECT id, name, base_url, api_key_enc FROM model_services WHERE is_active"
        )
        for row in await cur.fetchall():
            sid, name, base_url, key_enc = row
            try:
                api_key = decrypt(key_enc)
            except Exception:
                api_key = ""  # 解密失败时当不存在，调用时会报错，但不影响读取
            settings.services[sid] = ModelService(sid, name, base_url, api_key)

        cur = await conn.execute(
            "SELECT id, service_id, model_name, thinking_on, thinking_off, json_mode "
            "FROM model_configs WHERE is_active"
        )
        for row in await cur.fetchall():
            mid, sid, mname, ton, toff, jmode = row
            svc = settings.services.get(sid)
            if svc:
                settings.models[mid] = ModelConfig(
                    mid, svc, mname, ton or {}, toff or {}, jmode
                )

        cur = await conn.execute(
            "SELECT role, primary_model, fallback_model, thinking, max_tokens, temperature "
            "FROM role_configs"
        )
        for row in await cur.fetchall():
            role, pm, fm, thinking, max_t, temp = row
            settings.roles[role] = RoleConfig(
                role=role,
                primary=settings.models.get(pm) if pm else None,
                fallback=settings.models.get(fm) if fm else None,
                thinking=bool(thinking),
                max_tokens=int(max_t),
                temperature=float(temp),
            )

        cur = await conn.execute("SELECT key, value FROM run_params")
        settings.params = {row[0]: row[1] for row in await cur.fetchall()}

    _CACHE = {"settings": settings}
    _CACHE_AT = now
    return settings


def invalidate() -> None:
    global _CACHE_AT
    _CACHE_AT = 0.0


def param_int(params: dict[str, str], key: str, default: int) -> int:
    try:
        return int(params.get(key, default))
    except (ValueError, TypeError):
        return default
