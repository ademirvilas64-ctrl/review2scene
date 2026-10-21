"""设置页 API：模型服务、模型、角色、运行参数。

写操作需要管理员口令（X-Admin-Token 请求头，与环境变量 ADMIN_TOKEN 比对）。
读操作公开（任何人能看到当前用的模型名，看不到 Key）。
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field, SecretStr

from app.config import get_settings
from app.db import aconnect
from app.llm.config import invalidate
from app.llm.crypto import decrypt, encrypt

router = APIRouter()


# ── 权限 ──────────────────────────────────────────────────────────────────────

def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    token = get_settings().admin_token
    if not token:
        raise HTTPException(status_code=503, detail="未设置 ADMIN_TOKEN，设置页不可用")
    if not x_admin_token or not secrets.compare_digest(x_admin_token.encode(), token.encode()):
        raise HTTPException(status_code=401, detail="管理员口令不正确")


AdminDep = Depends(require_admin)


# ── 模型服务 ───────────────────────────────────────────────────────────────────

class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=1)
    api_key: SecretStr


class ServiceUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: SecretStr | None = None


def _mask_key(enc: str) -> str:
    try:
        plain = decrypt(enc)
        return "…" + plain[-4:] if len(plain) >= 4 else "***"
    except Exception:
        return "（解密失败）"


@router.get("/services")
async def list_services() -> list[dict]:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, name, base_url, api_key_enc, is_active FROM model_services ORDER BY id"
        )
        return [
            {"id": r[0], "name": r[1], "base_url": r[2], "api_key_tail": _mask_key(r[3]), "is_active": r[4]}
            for r in await cur.fetchall()
        ]


@router.post("/services", dependencies=[AdminDep])
async def create_service(body: ServiceIn) -> dict:
    enc = encrypt(body.api_key.get_secret_value())
    async with await aconnect() as conn:
        cur = await conn.execute(
            "INSERT INTO model_services (name, base_url, api_key_enc) VALUES (%s,%s,%s) RETURNING id",
            (body.name, body.base_url, enc),
        )
        row = await cur.fetchone()
    invalidate()
    return {"id": row[0]}


@router.patch("/services/{sid}", dependencies=[AdminDep])
async def update_service(sid: int, body: ServiceUpdate) -> dict:
    async with await aconnect() as conn:
        if body.name is not None:
            await conn.execute("UPDATE model_services SET name=%s WHERE id=%s", (body.name, sid))
        if body.base_url is not None:
            await conn.execute("UPDATE model_services SET base_url=%s WHERE id=%s", (body.base_url, sid))
        if body.api_key is not None:
            enc = encrypt(body.api_key.get_secret_value())
            await conn.execute("UPDATE model_services SET api_key_enc=%s WHERE id=%s", (enc, sid))
    invalidate()
    return {"ok": True}


@router.delete("/services/{sid}", dependencies=[AdminDep])
async def delete_service(sid: int) -> dict:
    async with await aconnect() as conn:
        await conn.execute("UPDATE model_services SET is_active=false WHERE id=%s", (sid,))
    invalidate()
    return {"ok": True}


# ── 模型 ────────────────────────────────────────────────────────────────────────

class ModelIn(BaseModel):
    service_id: int
    model_name: str = Field(min_length=1, max_length=120)
    thinking_on: dict[str, Any] | None = None
    thinking_off: dict[str, Any] | None = None
    json_mode: bool = True


@router.get("/models")
async def list_models() -> list[dict]:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, service_id, model_name, thinking_on, thinking_off, json_mode, is_active "
            "FROM model_configs ORDER BY id"
        )
        return [
            {"id": r[0], "service_id": r[1], "model_name": r[2],
             "thinking_on": r[3], "thinking_off": r[4], "json_mode": r[5], "is_active": r[6]}
            for r in await cur.fetchall()
        ]


@router.post("/models", dependencies=[AdminDep])
async def create_model(body: ModelIn) -> dict:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "INSERT INTO model_configs (service_id, model_name, thinking_on, thinking_off, json_mode) "
            "VALUES (%s,%s,%s,%s,%s) RETURNING id",
            (body.service_id, body.model_name,
             body.thinking_on, body.thinking_off, body.json_mode),
        )
        row = await cur.fetchone()
    invalidate()
    return {"id": row[0]}


@router.delete("/models/{mid}", dependencies=[AdminDep])
async def delete_model(mid: int) -> dict:
    async with await aconnect() as conn:
        await conn.execute("UPDATE model_configs SET is_active=false WHERE id=%s", (mid,))
    invalidate()
    return {"ok": True}


# ── 角色 ─────────────────────────────────────────────────────────────────────────

ROLES = ["extract", "classify", "theme_cell", "write_card", "verify"]


class RoleIn(BaseModel):
    primary_model: int | None = None
    fallback_model: int | None = None
    thinking: bool = False
    max_tokens: int = Field(default=4096, ge=256, le=32768)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)


@router.get("/roles")
async def list_roles() -> list[dict]:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT role, primary_model, fallback_model, thinking, max_tokens, temperature FROM role_configs"
        )
        existing = {r[0]: r for r in await cur.fetchall()}
    return [
        {"role": role,
         "primary_model": existing.get(role, (None,) * 6)[1] if role in existing else None,
         "fallback_model": existing.get(role, (None,) * 6)[2] if role in existing else None,
         "thinking": existing.get(role, (None, None, None, False))[3] if role in existing else False,
         "max_tokens": existing.get(role, (None,) * 5 + (4096,))[4] if role in existing else 4096,
         "temperature": existing.get(role, (None,) * 5 + (0.0, 0.0))[5] if role in existing else 0.0}
        for role in ROLES
    ]


@router.put("/roles/{role}", dependencies=[AdminDep])
async def upsert_role(role: str, body: RoleIn) -> dict:
    if role not in ROLES:
        raise HTTPException(status_code=400, detail=f"未知角色，可用：{ROLES}")
    async with await aconnect() as conn:
        await conn.execute(
            """
            INSERT INTO role_configs (role, primary_model, fallback_model, thinking, max_tokens, temperature)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (role) DO UPDATE SET
              primary_model=EXCLUDED.primary_model, fallback_model=EXCLUDED.fallback_model,
              thinking=EXCLUDED.thinking, max_tokens=EXCLUDED.max_tokens,
              temperature=EXCLUDED.temperature, updated_at=now()
            """,
            (role, body.primary_model, body.fallback_model, body.thinking, body.max_tokens, body.temperature),
        )
    invalidate()
    return {"ok": True}


# ── 运行参数 ──────────────────────────────────────────────────────────────────────

class ParamIn(BaseModel):
    value: str = Field(min_length=1, max_length=200)


@router.get("/params")
async def list_params() -> list[dict]:
    async with await aconnect() as conn:
        cur = await conn.execute("SELECT key, value, description FROM run_params ORDER BY key")
        return [{"key": r[0], "value": r[1], "description": r[2]} for r in await cur.fetchall()]


@router.put("/params/{key}", dependencies=[AdminDep])
async def set_param(key: str, body: ParamIn) -> dict:
    async with await aconnect() as conn:
        await conn.execute(
            "UPDATE run_params SET value=%s, updated_at=now() WHERE key=%s",
            (body.value, key),
        )
        cur = await conn.execute("SELECT key FROM run_params WHERE key=%s", (key,))
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail=f"参数 {key!r} 不存在")
    invalidate()
    return {"ok": True}
