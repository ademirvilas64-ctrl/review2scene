"""小红书笔记的采集流程（PLAN §5.2 v4.13）：搜索 → 分配详情 → 取详情 → 规则筛 → 模型筛 → 抽取。

- xhs_search：一个研究里一款车的一个搜索词（xhs_queries 一行）。搜到的笔记记进 xhs_study_notes；
  同一篇被几个词搜到只记一篇，记下它在每个词结果里的名次。
- 一款车的搜索词都结束后统一分配：视频直接筛掉；其余各搜索词按名次轮流取、跨词去重，每款车最多
  xhs_max_notes_per_vehicle 篇，超出的标 over_cap。库里已有详情的笔记不重抓，直接往下走。
- xhs_detail：取一篇笔记的详情，存成一条口碑（「标题」「正文」两段，原文一字不改），然后规则筛。
- xhs_screen（模型任务）：判成「车主真实体验」的保留并排抽取，其余标 model_out，都留理由。
- 小红书停了（被拦、登录过期、当天额度用完、组件没配置）：这个研究剩下的小红书任务全部结束，
  没搜的词、没取的笔记标 stopped，原因写进 stage_notes.xhs。汽车之家那一路照常出卡。
"""

from __future__ import annotations

import json
import logging
from typing import Any

import psycopg

from app.llm.config import Settings, param_int
from app.scope import load_scope
from app.sources import xiaohongshu as xhs
from app.stages.extract import XHS_PROMPT_VERSION
from app.stages.xhs_screen import KEEP_VERDICT, SCREEN_PROMPT_VERSION, judge_note, rule_filter

logger = logging.getLogger(__name__)

PLATFORM = "xiaohongshu"
FETCH_TYPES = ("xhs_search", "xhs_detail")   # 用账号的任务，worker 里排一条队
TASK_TYPES = FETCH_TYPES + ("xhs_screen",)
# 搜索词（PLAN §5.2 ⑥ v4.15）：车主自己会写的话。v4.13 是 8 个用车场景分类词外加只搜车型名，招来的多是销售号和晒车帖
DEFAULT_SCENE_WORDS = ["真实感受", "用了半年", "吐槽", "长途自驾", "带娃", "带爸妈", "接客户", "车里午休", "冬天用车"]


# ── 搜索词与分配（纯函数）────────────────────────────────────────────────────

def scene_words(params: dict[str, str]) -> list[str]:
    """设置页的搜索词表（JSON 数组）；读不出来就用默认的 9 个。"""
    try:
        words = json.loads(params.get("xhs_scene_words") or "")
    except (TypeError, ValueError):
        return list(DEFAULT_SCENE_WORDS)
    if not isinstance(words, list):
        return list(DEFAULT_SCENE_WORDS)
    cleaned: list[str] = []
    for w in words:
        w = str(w).strip()
        if w and w not in cleaned:
            cleaned.append(w)
    return cleaned


def default_search_name(brand: str | None, name: str) -> str:
    """搜索用的车型名默认「品牌 + 车系名」；车系名已带品牌的不重复加。"""
    brand = (brand or "").strip()
    name = name.strip()
    if not brand or name.startswith(brand):
        return name
    return f"{brand}{name}"


def build_queries(name: str, words: list[str]) -> list[tuple[int, str | None, str]]:
    """一款车的搜索词：[(序号, 词, 搜索词)]，每个词搜「车型名 + 词」（v4.15 起不再只搜车型名）。"""
    return [(i, w, f"{name} {w}") for i, w in enumerate(words, start=1)]


def allocate(notes: list[dict[str, Any]], queries: list[str], cap: int) -> tuple[list[str], list[str]]:
    """各搜索词按名次轮流取、跨词去重，最多 cap 篇。notes: [{note_id, hits: {搜索词: 名次}}]。
    返回（选中的笔记，按取的顺序；超出上限没选的笔记）。"""
    queues = {
        q: [n["note_id"] for n in sorted((n for n in notes if q in n["hits"]), key=lambda n: n["hits"][q])]
        for q in queries
    }
    picked: list[str] = []
    seen: set[str] = set()
    while len(picked) < cap and any(queues.values()):
        for q in queries:
            queue = queues[q]
            while queue and queue[0] in seen:
                queue.pop(0)
            if queue and len(picked) < cap:
                note_id = queue.pop(0)
                picked.append(note_id)
                seen.add(note_id)
    over = [n["note_id"] for n in notes if n["note_id"] not in seen]
    return picked, over


# ── 数据库 ───────────────────────────────────────────────────────────────────

async def _set_note(
    conn: psycopg.AsyncConnection, study_id: int, series_id: int, note_id: str, status: str, *,
    reason: str | None = None, verdict: str | None = None, review_id: int | None = None,
) -> None:
    await conn.execute(
        "UPDATE xhs_study_notes SET status=%s, reason=%s, verdict=coalesce(%s, verdict), "
        "review_id=coalesce(%s, review_id), updated_at=now() "
        "WHERE study_id=%s AND series_id=%s AND note_id=%s",
        (status, reason, verdict, review_id, study_id, series_id, note_id),
    )


async def _library_review(conn: psycopg.AsyncConnection, note_id: str) -> int | None:
    """库里已经取过详情的同一篇笔记。"""
    cur = await conn.execute(
        "SELECT id FROM reviews WHERE platform=%s AND show_id=%s AND xhs_raw IS NOT NULL", (PLATFORM, note_id),
    )
    row = await cur.fetchone()
    return row[0] if row else None


async def _search_name(conn: psycopg.AsyncConnection, study_id: int, series_id: int) -> str:
    cur = await conn.execute(
        "SELECT st.xhs_search_names ->> %s, s.name, s.brand FROM studies st, series s WHERE st.id=%s AND s.id=%s",
        (str(series_id), study_id, series_id),
    )
    name, series_name, brand = await cur.fetchone()
    return name or default_search_name(brand, series_name)


async def _save_note(conn: psycopg.AsyncConnection, series_id: int, xsec_token: str | None,
                     note: dict[str, Any]) -> int:
    """一篇笔记存成一条口碑：标题、正文两段（没有标题就只有正文），原文一字不改。"""
    async with conn.transaction():
        cur = await conn.execute(
            """
            INSERT INTO reviews
              (platform, series_id, show_id, title, post_time, username, author_id,
               xhs_token, xhs_stats, xhs_raw, fetched_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
            ON CONFLICT (platform, show_id) DO UPDATE SET
              title=EXCLUDED.title, post_time=EXCLUDED.post_time, username=EXCLUDED.username,
              author_id=EXCLUDED.author_id, xhs_token=EXCLUDED.xhs_token, xhs_stats=EXCLUDED.xhs_stats,
              xhs_raw=EXCLUDED.xhs_raw, fetched_at=now()
            RETURNING id
            """,
            (
                PLATFORM, series_id, note["note_id"], note["title"], note["post_date"], note["author_name"],
                note["author_id"], xsec_token, json.dumps(note["stats"], ensure_ascii=False),
                json.dumps(note["raw"], ensure_ascii=False),
            ),
        )
        (review_id,) = await cur.fetchone()
        await conn.execute("DELETE FROM review_sections WHERE review_id=%s", (review_id,))
        rows = [(review_id, 1, "正文", note["content"])]
        if note["title"]:
            rows.insert(0, (review_id, 0, "标题", note["title"]))
        async with conn.cursor() as cur:
            await cur.executemany(
                "INSERT INTO review_sections (review_id, seq, name, body) VALUES (%s,%s,%s,%s)", rows,
            )
    return review_id


async def _apply_verdict(conn: psycopg.AsyncConnection, study_id: int, series_id: int, note_id: str,
                         review_id: int, verdict: str, reason: str | None) -> None:
    if verdict != KEEP_VERDICT:
        await _set_note(conn, study_id, series_id, note_id, "model_out", verdict=verdict, reason=reason)
        return
    await _set_note(conn, study_id, series_id, note_id, "kept", verdict=verdict, reason=reason)
    cur = await conn.execute(
        "SELECT 1 FROM extractions WHERE review_id=%s AND prompt_version=%s AND result IS NOT NULL",
        (review_id, XHS_PROMPT_VERSION),
    )
    if not await cur.fetchone():
        await conn.execute(
            "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,'extract',%s)",
            (study_id, series_id, json.dumps({"review_id": review_id})),
        )


async def _after_detail(conn: psycopg.AsyncConnection, study_id: int, series_id: int, note_id: str,
                        review_id: int, settings: Settings) -> None:
    """有了详情之后：规则筛，通过的沿用已有判定或排模型判定。"""
    cur = await conn.execute(
        """
        SELECT r.series_id, s.name, r.post_time, r.screen_verdict, r.screen_reason, r.screen_version, n.note_type,
               (SELECT body FROM review_sections WHERE review_id = r.id AND name = '正文')
        FROM reviews r JOIN series s ON s.id = r.series_id
        JOIN xhs_study_notes n ON n.study_id=%s AND n.series_id=%s AND n.note_id=%s
        WHERE r.id=%s
        """,
        (study_id, series_id, note_id, review_id),
    )
    (owner_series, owner_name, post_time, verdict, reason, version, note_type, body) = await cur.fetchone()
    if owner_series != series_id:
        # 同一篇被两款车都搜到：口碑只归一款车，另一款不算
        await _set_note(conn, study_id, series_id, note_id, "rule_out", review_id=review_id,
                        reason=f"这篇笔记已归到「{owner_name}」下")
        return
    scope = await load_scope(conn, study_id)
    out = rule_filter(note_type=note_type or "", content=body or "", post_time=post_time, scope=scope,
                      min_length=param_int(settings.params, "xhs_min_content_length", 30))
    if out is None and body:
        cur = await conn.execute(
            """
            SELECT n.title FROM xhs_study_notes n
            JOIN review_sections s ON s.review_id = n.review_id AND s.name = '正文'
            WHERE n.study_id=%s AND n.series_id=%s AND n.note_id <> %s
              AND n.status IN ('judging', 'kept', 'model_out') AND s.body = %s
            LIMIT 1
            """,
            (study_id, series_id, note_id, body),
        )
        dup = await cur.fetchone()
        if dup:
            out = f"和《{dup[0] or '无标题'}》内容重复"
    if out:
        await _set_note(conn, study_id, series_id, note_id, "rule_out", reason=out, review_id=review_id)
        return
    if version == SCREEN_PROMPT_VERSION and verdict:
        await _apply_verdict(conn, study_id, series_id, note_id, review_id, verdict, reason)
        return
    await _set_note(conn, study_id, series_id, note_id, "judging", review_id=review_id)
    await conn.execute(
        "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,'xhs_screen',%s)",
        (study_id, series_id, json.dumps({"note_id": note_id, "review_id": review_id})),
    )


async def _allocate_if_ready(conn: psycopg.AsyncConnection, study_id: int, series_id: int,
                             settings: Settings) -> None:
    """这款车的搜索词都结束了就分配详情。锁住这款车的搜索词行，多个 worker 不会重复分配。"""
    library: list[tuple[str, int]] = []
    async with conn.transaction():
        cur = await conn.execute(
            "SELECT query, status FROM xhs_queries WHERE study_id=%s AND series_id=%s ORDER BY seq FOR UPDATE",
            (study_id, series_id),
        )
        queries = await cur.fetchall()
        if not queries or any(status == "pending" for _, status in queries):
            return
        cur = await conn.execute(
            "SELECT note_id, note_type, hits FROM xhs_study_notes "
            "WHERE study_id=%s AND series_id=%s AND status='found'",
            (study_id, series_id),
        )
        found = await cur.fetchall()
        if not found:
            return
        cap = param_int(settings.params, "xhs_max_notes_per_vehicle", 120)
        notes = [{"note_id": n, "hits": hits or {}} for n, note_type, hits in found if note_type != "video"]
        picked, over = allocate(notes, [q for q, _ in queries], cap)
        for note_id, note_type, _ in found:
            if note_type == "video":
                await _set_note(conn, study_id, series_id, note_id, "rule_out", reason="视频笔记（内容在视频里，读不到）")
        for note_id in over:
            await _set_note(conn, study_id, series_id, note_id, "over_cap",
                            reason=f"超过每款车 {cap} 篇的上限，没有取详情")
        for note_id in picked:
            review_id = await _library_review(conn, note_id)
            if review_id is not None:
                library.append((note_id, review_id))
                await _set_note(conn, study_id, series_id, note_id, "queued", review_id=review_id)
                continue
            await _set_note(conn, study_id, series_id, note_id, "queued")
            await conn.execute(
                "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,'xhs_detail',%s)",
                (study_id, series_id, json.dumps({"note_id": note_id})),
            )
        logger.info("研究 %d 车系 %d：小红书候选 %d 篇，取 %d 篇（库里已有 %d 篇），超出上限 %d 篇",
                    study_id, series_id, len(found), len(picked), len(library), len(over))
    for note_id, review_id in library:
        await _after_detail(conn, study_id, series_id, note_id, review_id, settings)


# ── 任务处理器 ────────────────────────────────────────────────────────────────

async def handle_search(conn: psycopg.AsyncConnection, task: dict, settings: Settings) -> None:
    study_id, series_id = task["study_id"], task["series_id"]
    query_id = (task["payload"] or {})["query_id"]
    await conn.execute(
        "UPDATE studies SET status='running', updated_at=now() WHERE id=%s AND status='pending'", (study_id,),
    )
    cur = await conn.execute("SELECT query, status FROM xhs_queries WHERE id=%s", (query_id,))
    row = await cur.fetchone()
    if not row or row[1] != "pending":
        return
    query = row[0]
    try:
        notes = await xhs.search(query)
    except (xhs.XhsStopped, xhs.XhsBusy):
        raise
    except xhs.XhsError as exc:
        logger.warning("小红书搜索「%s」失败：%s", query, exc)
        await conn.execute(
            "UPDATE xhs_queries SET status='failed', error=%s, finished_at=now() WHERE id=%s",
            (str(exc)[:300], query_id),
        )
    else:
        async with conn.transaction():
            for note in notes:
                await conn.execute(
                    """
                    INSERT INTO xhs_study_notes
                      (study_id, series_id, note_id, xsec_token, title, author_id, author_name, note_type, hits)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s, jsonb_build_object(%s::text, %s::int))
                    ON CONFLICT (study_id, series_id, note_id) DO UPDATE SET
                      hits = xhs_study_notes.hits || EXCLUDED.hits,
                      xsec_token = coalesce(EXCLUDED.xsec_token, xhs_study_notes.xsec_token),
                      updated_at = now()
                    """,
                    (study_id, series_id, note["note_id"], note["xsec_token"], note["title"], note["author_id"],
                     note["author_name"], note["type"], query, note["rank"]),
                )
            await conn.execute(
                "UPDATE xhs_queries SET status='done', found=%s, error=NULL, finished_at=now() WHERE id=%s",
                (len(notes), query_id),
            )
    await _allocate_if_ready(conn, study_id, series_id, settings)


async def handle_detail(conn: psycopg.AsyncConnection, task: dict, settings: Settings) -> None:
    study_id, series_id = task["study_id"], task["series_id"]
    note_id = (task["payload"] or {})["note_id"]
    cur = await conn.execute(
        "SELECT status, xsec_token FROM xhs_study_notes WHERE study_id=%s AND series_id=%s AND note_id=%s",
        (study_id, series_id, note_id),
    )
    row = await cur.fetchone()
    if not row or row[0] != "queued":
        return
    xsec_token = row[1]
    review_id = await _library_review(conn, note_id)  # 等待期间别的研究可能已经取过
    if review_id is None:
        try:
            note = await xhs.fetch_detail(note_id, xsec_token)
        except (xhs.XhsStopped, xhs.XhsBusy):
            raise
        except xhs.XhsError as exc:
            await _set_note(conn, study_id, series_id, note_id, "failed", reason=str(exc)[:300])
            return
        review_id = await _save_note(conn, series_id, xsec_token, note)
        await conn.execute(
            "UPDATE xhs_study_notes SET note_type=coalesce(nullif(%s, ''), note_type), "
            "title=coalesce(nullif(%s, ''), title) WHERE study_id=%s AND series_id=%s AND note_id=%s",
            (note["type"], note["title"], study_id, series_id, note_id),
        )
    await _after_detail(conn, study_id, series_id, note_id, review_id, settings)


async def handle_screen(conn: psycopg.AsyncConnection, task: dict, settings: Settings, semaphore=None) -> None:
    study_id, series_id = task["study_id"], task["series_id"]
    payload = task["payload"] or {}
    note_id, review_id = payload["note_id"], payload["review_id"]
    cur = await conn.execute(
        """
        SELECT n.status, r.title, r.username, r.screen_verdict, r.screen_reason, r.screen_version,
               (SELECT body FROM review_sections WHERE review_id = r.id AND name = '正文')
        FROM xhs_study_notes n JOIN reviews r ON r.id = %s
        WHERE n.study_id=%s AND n.series_id=%s AND n.note_id=%s
        """,
        (review_id, study_id, series_id, note_id),
    )
    row = await cur.fetchone()
    if not row or row[0] != "judging":
        return
    _, title, author, verdict, reason, version, body = row
    if version != SCREEN_PROMPT_VERSION or not verdict:
        vehicle = await _search_name(conn, study_id, series_id)
        verdict, reason = await judge_note(settings, vehicle=vehicle, title=title or "", content=body or "",
                                           author=author, semaphore=semaphore)
        await conn.execute(
            "UPDATE reviews SET screen_verdict=%s, screen_reason=%s, screen_version=%s WHERE id=%s",
            (verdict, reason, SCREEN_PROMPT_VERSION, review_id),
        )
    await _apply_verdict(conn, study_id, series_id, note_id, review_id, verdict, reason)


async def stop_study(conn: psycopg.AsyncConnection, study_id: int, reason: str, task_id: int | None = None) -> None:
    """小红书这一路停下：剩下的搜索、取详情任务结束，没做的词和笔记标 stopped，原因写进 stage_notes.xhs。
    已取到详情的笔记照常判定、抽取，汽车之家不受影响。"""
    async with conn.transaction():
        await conn.execute(
            "UPDATE tasks SET status='done', finished_at=now(), claimed_by=NULL, last_error=%s "
            "WHERE study_id=%s AND task_type = ANY(%s) AND (status IN ('pending', 'retry') OR id = %s)",
            (reason, study_id, list(FETCH_TYPES), task_id),
        )
        await conn.execute(
            "UPDATE xhs_queries SET status='stopped', error=%s, finished_at=now() WHERE study_id=%s AND status='pending'",
            (reason, study_id),
        )
        await conn.execute(
            "UPDATE xhs_study_notes SET status='stopped', reason=%s, updated_at=now() "
            "WHERE study_id=%s AND status IN ('found', 'queued')",
            (reason, study_id),
        )
        await conn.execute(
            "UPDATE studies SET stage_notes = stage_notes || "
            "jsonb_build_object('xhs', jsonb_build_object('stopped', %s::text, 'at', now())), updated_at=now() "
            "WHERE id=%s",
            (reason, study_id),
        )


async def on_task_failed(conn: psycopg.AsyncConnection, task: dict, error: str, settings: Settings) -> None:
    """小红书任务多次失败、放弃之后：对应的搜索词或笔记标成失败，这款车不至于一直等着分配。"""
    payload = task["payload"] or {}
    study_id, series_id = task["study_id"], task["series_id"]
    if task["task_type"] == "xhs_search":
        await conn.execute(
            "UPDATE xhs_queries SET status='failed', error=%s, finished_at=now() WHERE id=%s AND status='pending'",
            (error[:300], payload.get("query_id")),
        )
        await _allocate_if_ready(conn, study_id, series_id, settings)
    elif task["task_type"] in ("xhs_detail", "xhs_screen"):
        what = "取详情" if task["task_type"] == "xhs_detail" else "模型判定"
        await conn.execute(
            "UPDATE xhs_study_notes SET status='failed', reason=%s, updated_at=now() "
            "WHERE study_id=%s AND series_id=%s AND note_id=%s AND status IN ('queued', 'judging')",
            (f"{what}多次失败：{error}"[:300], study_id, series_id, payload.get("note_id")),
        )
