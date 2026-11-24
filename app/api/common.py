"""接口共用的小函数。"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

PLATFORM_NAMES = {"autohome": "汽车之家", "xiaohongshu": "小红书"}


def mask_nickname(name: str | None) -> str:
    """平台内显示脱敏昵称（PLAN §7.7）：保留前 1–2 个字和最后 1 个字，如"千纸***0"。"""
    name = (name or "").strip()
    if not name:
        return "匿名车主"
    if len(name) <= 2:
        return name[0] + "*"
    head = 2 if len(name) >= 5 else 1
    return name[:head] + "***" + name[-1]


def short_label(short_no: int) -> str:
    """研究内显示的短号 R2S-05（PLAN §6.7）。"""
    return f"R2S-{short_no:02d}"


async def resolve_card(conn, key: str) -> dict[str, Any]:
    """按完整编号（R2S-12-05）或数据库 id 找卡。"""
    if key.isdigit():
        cur = await conn.execute("SELECT id, study_id, short_no, card_no FROM cards WHERE id=%s", (int(key),))
    else:
        cur = await conn.execute("SELECT id, study_id, short_no, card_no FROM cards WHERE card_no=%s", (key,))
    row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "场景卡不存在")
    return {"id": row[0], "study_id": row[1], "short_no": row[2], "no": row[3]}
