"""设置页 API：模型服务、模型、角色、运行参数。

写操作需要管理员口令（X-Admin-Token 请求头，与环境变量 ADMIN_TOKEN 比对）。
读操作公开（任何人能看到当前用的模型名，看不到 Key）。
"""

from __future__ import annotations

import json
import secrets
import time
from typing import Any
from urllib.parse import unquote

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, SecretStr

from app.config import get_settings
from app.db import aconnect
from app.llm.client import CONFIG_HINTS, chat_endpoint, deep_merge, sanitize
from app.llm.config import invalidate
from app.llm.crypto import decrypt, encrypt

router = APIRouter()


# ── 权限 ──────────────────────────────────────────────────────────────────────

def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    token = get_settings().admin_token
    if not token:
        raise HTTPException(status_code=503, detail="未设置 ADMIN_TOKEN，设置页不可用")
    # 前端按 URI 编码发送（请求头放不了中文），这里解码后再比对
    given = unquote(x_admin_token or "")
    if not given or not secrets.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status_code=401, detail="管理员口令不正确")


AdminDep = Depends(require_admin)


@router.get("/check", dependencies=[AdminDep])
async def check_admin() -> dict:
    """保存口令时先核对一次，口令不对当场提示，不用等到添加服务时才发现。"""
    return {"ok": True}


# ── 模型服务 ───────────────────────────────────────────────────────────────────

class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=1)
    api_key: SecretStr


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    base_url: str | None = Field(default=None, min_length=1)
    api_key: SecretStr | None = None
    is_active: bool | None = None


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
        if body.api_key is not None and body.api_key.get_secret_value():
            enc = encrypt(body.api_key.get_secret_value())
            await conn.execute("UPDATE model_services SET api_key_enc=%s WHERE id=%s", (enc, sid))
        if body.is_active is not None:
            await conn.execute("UPDATE model_services SET is_active=%s WHERE id=%s", (body.is_active, sid))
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


def _jsonb(value: dict[str, Any] | None) -> Jsonb | None:
    # psycopg 不会自动把 dict 转成 jsonb，直接传会报 "cannot adapt type 'dict'"
    return Jsonb(value) if value is not None else None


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
            (body.service_id, body.model_name, _jsonb(body.thinking_on), _jsonb(body.thinking_off), body.json_mode),
        )
        row = await cur.fetchone()
    invalidate()
    return {"id": row[0]}


class ModelUpdate(BaseModel):
    model_name: str | None = Field(default=None, min_length=1, max_length=120)
    thinking_on: dict[str, Any] | None = None
    thinking_off: dict[str, Any] | None = None
    json_mode: bool | None = None
    is_active: bool | None = None


@router.patch("/models/{mid}", dependencies=[AdminDep])
async def update_model(mid: int, body: ModelUpdate) -> dict:
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        return {"ok": True}
    sets, args = [], []
    for col, val in fields.items():
        sets.append(f"{col}=%s")
        args.append(_jsonb(val) if col in ("thinking_on", "thinking_off") else val)
    async with await aconnect() as conn:
        await conn.execute(f"UPDATE model_configs SET {', '.join(sets)} WHERE id=%s", (*args, mid))
    invalidate()
    return {"ok": True}


# ── 测试连接（PLAN §8.1）──────────────────────────────────────────────────────

TEST_JSON_PROMPT = '只返回这个 JSON 对象，不要输出其他内容：{"ok": true, "n": 3}'
TEST_THINK_PROMPT = "15 和 27 的最小公倍数是多少？只回答一个数字。"


async def _try(client: httpx.AsyncClient, endpoint: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """发一次请求，不重试：测试连接要的是马上知道通不通。"""
    started = time.perf_counter()
    try:
        resp = await client.post(endpoint, json=payload, headers={"Authorization": f"Bearer {key}"})
    except httpx.TimeoutException:
        return {"error": "等了 60 秒没有响应", "ms": round((time.perf_counter() - started) * 1000)}
    except httpx.HTTPError as exc:
        return {"error": sanitize(f"连不上：{type(exc).__name__} {exc}", key, 200)}
    ms = round((time.perf_counter() - started) * 1000)
    if resp.status_code != 200:
        hint = CONFIG_HINTS.get(resp.status_code, "")
        return {"error": f"HTTP {resp.status_code} {hint}：{sanitize(resp.text, key, 200)}", "ms": ms}
    try:
        msg = (resp.json().get("choices") or [{}])[0].get("message") or {}
    except (ValueError, AttributeError):
        return {"error": f"返回的不是 OpenAI 兼容格式：{sanitize(resp.text, key, 200)}", "ms": ms}
    return {"ms": ms, "content": msg.get("content") or "", "reasoning": msg.get("reasoning_content") or ""}


@router.post("/models/{mid}/test", dependencies=[AdminDep])
async def test_model(mid: int) -> dict:
    """用这个模型当前存的配置发两次最小请求：关思考 + JSON 模式一次、开思考一次。结果记下来，运行状态里显示（v4.16）。"""
    result = await run_model_test(mid)
    await record_model_check(mid, result["checks"])
    return result


async def record_model_check(mid: int, checks: list[dict[str, Any]]) -> None:
    """连通、JSON 输出都通过算正常；没通过的写进说明。开启思考只影响开了思考的角色，不算不正常，只写进说明。"""
    failed = [c for c in checks if not c["pass"]]
    ok = not any(c["name"] in ("连通", "JSON 输出") for c in failed)
    if failed:
        note = "；".join(f"{c['name']}：{c['note']}" for c in failed)
    else:
        note = next((c["note"] for c in checks if c["name"] == "连通"), "")
    async with await aconnect() as conn:
        await conn.execute(
            "INSERT INTO model_checks (model_id, ok, note, checked_at) VALUES (%s, %s, %s, now()) "
            "ON CONFLICT (model_id) DO UPDATE SET ok = EXCLUDED.ok, note = EXCLUDED.note, checked_at = now()",
            (mid, ok, note[:300]),
        )


async def run_model_test(mid: int) -> dict:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT m.model_name, m.thinking_on, m.thinking_off, m.json_mode, s.base_url, s.api_key_enc "
            "FROM model_configs m JOIN model_services s ON s.id = m.service_id WHERE m.id=%s",
            (mid,),
        )
        row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "模型不存在")
    name, t_on, t_off, json_mode, base_url, key_enc = row
    try:
        key = decrypt(key_enc)
    except Exception:
        raise HTTPException(400, "存的 Key 解不开：主密钥（MODEL_SECRET_KEY）换过了，请到「模型服务」重新填写 Key")
    endpoint = chat_endpoint(base_url)
    checks: list[dict[str, Any]] = []

    off: dict[str, Any] = {"model": name, "temperature": 0, "max_tokens": 200,
                           "messages": [{"role": "user", "content": TEST_JSON_PROMPT}]}
    if json_mode:
        off["response_format"] = {"type": "json_object"}
    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await _try(client, endpoint, key, deep_merge(off, t_off or {}))
        if "error" in r:
            checks.append({"name": "连通", "pass": False, "note": r["error"]})
            return {"model": name, "endpoint": endpoint, "checks": checks}
        checks.append({"name": "连通", "pass": True, "note": f"耗时 {r['ms']} ms"})
        checks.append({
            "name": "关闭思考", "pass": not r["reasoning"],
            "note": "按「关闭思考参数」请求，没有返回思考内容" if not r["reasoning"]
            else "返回里仍有思考内容：「关闭思考参数」的写法这个网关不认，抽取会变慢、更容易截断",
        })
        try:
            parsed = json.loads(r["content"].strip().removeprefix("```json").removesuffix("```").strip())
            ok = isinstance(parsed, dict) and parsed.get("ok") is True
        except ValueError:
            ok = False
        checks.append({
            "name": "JSON 输出", "pass": ok,
            "note": ("JSON 模式" if json_mode else "未开 JSON 模式，靠提示词") + ("，输出可以直接解析" if ok
                    else f"，输出不是要求的 JSON：{sanitize(r['content'], key, 120)}"),
        })

        on: dict[str, Any] = {"model": name, "temperature": 0, "max_tokens": 2048,
                              "messages": [{"role": "user", "content": TEST_THINK_PROMPT}]}
        r = await _try(client, endpoint, key, deep_merge(on, t_on or {}))
        if "error" in r:
            checks.append({"name": "开启思考", "pass": False, "note": r["error"]})
        else:
            checks.append({
                "name": "开启思考", "pass": bool(r["reasoning"]),
                "note": f"耗时 {r['ms']} ms，返回了思考内容" if r["reasoning"]
                else f"耗时 {r['ms']} ms，没有返回思考内容：「开启思考参数」可能没生效（只影响开了思考的角色）",
            })
    return {"model": name, "endpoint": endpoint, "checks": checks}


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
