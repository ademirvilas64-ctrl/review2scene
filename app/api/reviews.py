"""单条口碑：全部分段、本卡命中位置（UTF-16）、它还支撑的其他卡（PLAN §7.5、§7.6）。

小红书笔记（v4.13）：分段是「标题」「正文」，另给标题和抓取时间；链接打不开时前端提示在 App 里搜标题。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.api.common import PLATFORM_NAMES, mask_nickname, resolve_card, short_label
from app.db import aconnect
from app.export import review_url
from app.stages.quotes import Utf16Index

router = APIRouter()


@router.get("/{review_id}")
async def review_detail(review_id: int, card: str | None = None) -> dict[str, Any]:
    async with await aconnect() as conn:
        cur = await conn.execute(
            """
            SELECT r.id, s.name, r.series_id, r.spec_name, r.post_time, r.username, r.platform, r.show_id,
                   r.is_auth, r.distance, r.buy_price, r.bought_date, r.purposes, r.title, r.xhs_token, r.fetched_at
            FROM reviews r JOIN series s ON s.id = r.series_id WHERE r.id=%s
            """,
            (review_id,),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "口碑不存在")
        cur = await conn.execute(
            "SELECT seq, name, score, note, body FROM review_sections WHERE review_id=%s ORDER BY seq", (review_id,),
        )
        sections = [dict(zip(["seq", "name", "score", "note", "text"], r)) for r in await cur.fetchall()]

        hits: list[dict[str, Any]] = []
        also: list[dict[str, Any]] = []
        if card:
            ref = await resolve_card(conn, card)
            cur = await conn.execute(
                """
                SELECT ce.node_key, ce.kind, en.role, en.section_seq, en.start_pos, en.end_pos, cn.label
                FROM card_evidence ce
                JOIN experience_nodes en ON en.id = ce.experience_node_id
                LEFT JOIN card_nodes cn ON cn.card_id = ce.card_id AND cn.node_key = ce.node_key
                WHERE ce.card_id=%s AND ce.review_id=%s
                ORDER BY en.section_seq, en.start_pos
                """,
                (ref["id"], review_id),
            )
            index = {s["seq"]: Utf16Index(s["text"]) for s in sections}
            for key, kind, role, seq, start, end, label in await cur.fetchall():
                to16 = index.get(seq)
                if to16 is None:
                    continue
                hits.append({
                    "section": seq, "start": to16(start), "end": to16(end), "key": key, "kind": kind,
                    "role": role, "label": label or ("反向声音" if kind == "counter" else role),
                })
            cur = await conn.execute(
                """
                SELECT DISTINCT c.card_no, c.short_no, c.title FROM card_evidence ce JOIN cards c ON c.id = ce.card_id
                WHERE ce.review_id=%s AND ce.kind='support' AND c.study_id=%s AND c.id <> %s
                ORDER BY c.short_no
                """,
                (review_id, ref["study_id"], ref["id"]),
            )
            also = [{"no": no, "short": short_label(sn), "title": title} for no, sn, title in await cur.fetchall()]

    (rid, series, series_id, spec, posted, username, platform, show_id, is_auth, distance, price, bought, purposes,
     title, xhs_token, fetched_at) = row
    return {
        "id": rid, "vehicle": series, "series_id": series_id, "spec": spec, "date": posted,
        "nickname": mask_nickname(username), "platform": PLATFORM_NAMES.get(platform, platform),
        "platform_key": platform, "title": title, "fetched_at": fetched_at,
        "url": review_url(platform, show_id, xhs_token), "is_auth": is_auth, "distance": distance, "buy_price": price,
        "bought_date": bought, "purposes": purposes or [],  # 车主勾选的购车用途（v4.10），核对按用途归的场景
        "sections": sections, "hits": hits, "also_supports": also,
    }
