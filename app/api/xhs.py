"""小红书账号与搜索设置（PLAN §5.2 v4.13）。

- 账号状态、今日用量、场景词表：公开读（发起研究页要看能不能勾小红书、今天还剩多少额度）。不调组件。
- 检查登录状态、取二维码、解绑、改场景词表：要管理员口令。扫码由管理员本人用手机完成，平台不代登录。
- 被小红书限制后不自动恢复：管理员处理过（比如在手机上完成验证）后点「重新检查」，组件说已登录才恢复。
- 研究页：小红书进度（进度接口里带上）、每个搜索词的效果、笔记清单（保留的、筛掉的都列出）。
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.common import mask_nickname
from app.api.settings import AdminDep
from app.db import aconnect
from app.llm.config import invalidate, load as load_settings, param_int
from app.sources import xiaohongshu as xhs
from app.stages.xhs_collect import scene_words
from app.stages.xhs_screen import VERDICTS

router = APIRouter()


def _http_error(exc: xhs.XhsError) -> HTTPException:
    if isinstance(exc, (xhs.XhsNotConfigured, xhs.XhsUnreachable)):
        return HTTPException(503, str(exc))
    if isinstance(exc, xhs.XhsBusy):
        return HTTPException(409, str(exc))
    return HTTPException(502, str(exc))


async def _snapshot() -> dict:
    async with await aconnect() as conn:
        snap = await xhs.account_snapshot(conn)
    params = (await load_settings()).params
    snap["scene_words"] = scene_words(params)
    snap["max_notes_per_vehicle"] = param_int(params, "xhs_max_notes_per_vehicle", 120)
    return snap


@router.get("/account")
async def account() -> dict:
    return await _snapshot()


@router.post("/account/check", dependencies=[AdminDep])
async def check_account() -> dict:
    try:
        await xhs.check_login()
    except (xhs.XhsNotConfigured, xhs.XhsUnreachable) as exc:
        raise _http_error(exc) from exc
    except xhs.XhsStopped:
        pass  # 被拦、登录失效已经写进账号状态，照常返回
    except xhs.XhsError as exc:
        raise _http_error(exc) from exc
    return await _snapshot()


@router.post("/account/qrcode", dependencies=[AdminDep])
async def account_qrcode() -> dict:
    try:
        return await xhs.login_qrcode()
    except xhs.XhsError as exc:
        raise _http_error(exc) from exc


@router.post("/account/unbind", dependencies=[AdminDep])
async def unbind_account() -> dict:
    try:
        await xhs.unbind()
    except xhs.XhsError as exc:
        raise _http_error(exc) from exc
    return await _snapshot()


class WordsIn(BaseModel):
    words: list[str] = Field(min_length=1, max_length=30)


@router.put("/words", dependencies=[AdminDep])
async def set_words(body: WordsIn) -> dict:
    """场景词表：每款车搜「车型名」和「车型名 + 每个场景词」。去掉空白和重复。"""
    words: list[str] = []
    for w in body.words:
        w = " ".join(w.split())
        if len(w) > 20:
            raise HTTPException(400, f"场景词「{w[:20]}…」太长，最多 20 个字")
        if w and w not in words:
            words.append(w)
    if not words:
        raise HTTPException(400, "至少留一个场景词")
    async with await aconnect() as conn:
        await conn.execute(
            "UPDATE run_params SET value=%s, updated_at=now() WHERE key='xhs_scene_words'",
            (json.dumps(words, ensure_ascii=False),),
        )
    invalidate()
    return await _snapshot()


# ── 研究里的小红书进度与笔记清单 ──────────────────────────────────────────────

NOTE_STATUS = {
    "found": "等分配", "queued": "等取详情", "judging": "等判定", "kept": "保留",
    "rule_out": "规则筛掉", "model_out": "模型筛掉",
    "over_cap": "超过每车上限，没取", "stopped": "小红书停了，没取", "failed": "没取到",
}


async def study_xhs_progress(conn, study_id: int) -> dict:
    """搜了几个词、候选几篇、筛掉几篇、保留几篇，每个搜索词的效果，停下的原因。"""
    cur = await conn.execute(
        """
        SELECT q.id, s.name, q.seq, q.word, q.query, q.status, q.found, q.error,
               count(DISTINCT n.note_id) FILTER (WHERE n.status = 'kept'),
               count(DISTINCT x.id)
        FROM xhs_queries q
        JOIN series s ON s.id = q.series_id
        LEFT JOIN xhs_study_notes n ON n.study_id = q.study_id AND n.series_id = q.series_id AND n.hits ? q.query
        LEFT JOIN experiences x ON x.study_id = q.study_id AND x.review_id = n.review_id AND n.status = 'kept'
          AND EXISTS (
            SELECT 1 FROM experience_nodes en
            JOIN card_evidence ce ON ce.experience_node_id = en.id AND ce.kind = 'support'
            WHERE en.experience_id = x.id)
        WHERE q.study_id = %s
        GROUP BY q.id, s.name ORDER BY q.series_id, q.seq
        """,
        (study_id,),
    )
    queries = [
        {"id": qid, "vehicle": vehicle, "seq": seq, "word": word, "query": query, "status": status,
         "found": found, "kept": kept, "in_cards": in_cards, "error": error}
        for qid, vehicle, seq, word, query, status, found, error, kept, in_cards in await cur.fetchall()
    ]
    cur = await conn.execute(
        "SELECT status, count(*), count(review_id) FROM xhs_study_notes WHERE study_id=%s GROUP BY status",
        (study_id,),
    )
    counts: dict[str, int] = {}
    fetched = 0
    for status, n, with_detail in await cur.fetchall():
        counts[status] = n
        fetched += with_detail
    cur = await conn.execute("SELECT stage_notes -> 'xhs' FROM studies WHERE id=%s", (study_id,))
    row = await cur.fetchone()
    stop = (row[0] or {}) if row else {}
    return {
        "queries": queries,
        "searched": sum(1 for q in queries if q["status"] in ("done", "failed")),
        "candidates": sum(counts.values()),
        "fetched": fetched,
        "kept": counts.get("kept", 0),
        "screened_out": counts.get("rule_out", 0) + counts.get("model_out", 0),
        "not_fetched": counts.get("over_cap", 0) + counts.get("stopped", 0) + counts.get("failed", 0),
        "pending": counts.get("found", 0) + counts.get("queued", 0) + counts.get("judging", 0),
        "stopped": stop.get("stopped"),
    }


@router.get("/studies/{study_id}/notes")
async def study_notes(study_id: int) -> dict:
    """这个研究搜到的全部笔记：保留的、筛掉的、没取到的都列出，带判定和理由。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            """
            SELECT n.note_id, s.name, coalesce(r.title, n.title), n.author_name, n.status, n.verdict, n.reason,
                   n.hits, coalesce(r.xhs_token, n.xsec_token), r.post_time, n.review_id
            FROM xhs_study_notes n
            JOIN series s ON s.id = n.series_id
            LEFT JOIN reviews r ON r.id = n.review_id
            WHERE n.study_id = %s
            ORDER BY n.series_id, CASE n.status WHEN 'kept' THEN 0 WHEN 'model_out' THEN 1 WHEN 'rule_out' THEN 2 ELSE 3 END,
                     r.post_time DESC NULLS LAST, n.note_id
            """,
            (study_id,),
        )
        rows = await cur.fetchall()
    items = []
    for note_id, vehicle, title, author, status, verdict, reason, hits, token, posted, review_id in rows:
        items.append({
            "note_id": note_id, "vehicle": vehicle, "title": title or "", "author": mask_nickname(author),
            "status": status, "status_label": NOTE_STATUS.get(status, status), "verdict": verdict, "reason": reason,
            "queries": sorted(hits or {}, key=lambda q: (hits or {})[q]), "url": xhs.note_url(note_id, token),
            "date": posted, "review_id": review_id,
        })
    return {"items": items, "verdicts": list(VERDICTS)}
