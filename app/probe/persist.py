"""④ 数据持久化：写入标记 → 重启 / 重新部署 db 后读回。

system_identifier 在数据库目录重新初始化时会变化：标记还在且它没变，就说明数据卷是持久的。
"""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import aconnect

router = APIRouter()

MARKER_DDL = """
CREATE TABLE IF NOT EXISTS m0_marker (
    id bigserial PRIMARY KEY,
    note text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    pg_started_at timestamptz,
    system_identifier text
)
"""


class MarkerIn(BaseModel):
    note: str = Field(min_length=1, max_length=200)


async def _scalar(conn, sql: str) -> Any:
    try:
        cur = await conn.execute(sql)
        row = await cur.fetchone()
        return row[0] if row else None
    except Exception as exc:  # 权限不足等情况只记原因，不影响其他字段
        return f"不可读：{type(exc).__name__}"


@router.get("/persist")
async def persist_status() -> dict:
    async with await aconnect() as conn:
        await conn.execute(MARKER_DDL)
        info = {
            "server_version": await _scalar(conn, "SHOW server_version"),
            "pg_started_at": await _scalar(conn, "SELECT pg_postmaster_start_time()"),
            "system_identifier": await _scalar(conn, "SELECT system_identifier::text FROM pg_control_system()"),
            "data_directory": await _scalar(conn, "SHOW data_directory"),
            "server_addr": await _scalar(conn, "SELECT inet_server_addr()::text"),
            "now": await _scalar(conn, "SELECT now()"),
        }
        cur = await conn.execute(
            "SELECT id, note, created_at, pg_started_at, system_identifier FROM m0_marker ORDER BY id DESC LIMIT 20"
        )
        markers = [dict(zip(["id", "note", "created_at", "pg_started_at", "system_identifier"], row))
                   for row in await cur.fetchall()]
        heartbeats: list[dict[str, Any]] = []
        if await _scalar(conn, "SELECT to_regclass('m0_heartbeat') IS NOT NULL") is True:
            cur = await conn.execute(
                "SELECT worker, started_at, beat_at, beats, round(extract(epoch FROM now() - beat_at))::int "
                "FROM m0_heartbeat ORDER BY beat_at DESC LIMIT 20"
            )
            heartbeats = [dict(zip(["worker", "started_at", "beat_at", "beats", "age_s"], row))
                          for row in await cur.fetchall()]
    return {**info, "markers": markers, "heartbeats": heartbeats}


@router.post("/persist/marker")
async def write_marker(body: MarkerIn) -> dict:
    async with await aconnect() as conn:
        await conn.execute(MARKER_DDL)
        cur = await conn.execute(
            "INSERT INTO m0_marker (note, pg_started_at, system_identifier) "
            "SELECT %s, pg_postmaster_start_time(), (SELECT system_identifier::text FROM pg_control_system()) "
            "RETURNING id, created_at",
            (body.note,),
        )
        row = await cur.fetchone()
    return {"id": row[0], "created_at": row[1]}
