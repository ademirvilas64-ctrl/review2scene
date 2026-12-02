"""研究 API：发起研究、研究记录、进度、体验列表、场景卡列表、勾选导出。"""

from __future__ import annotations

import json
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.common import PLATFORM_NAMES, short_label
from app.api.xhs import study_xhs_progress
from app.db import aconnect
from app.export import (
    append_headers, append_rows, card_row, load_cards, load_platform_owners, load_voices, main_headers, review_url,
    split_cards, stories_json, to_csv, to_xlsx,
)
from app.llm.config import load as load_settings, param_int
from app.marks import marker_label
from app.scenes import basis_label, group_scene, no_scene
from app.scope import DEFAULT_YEARS, YEAR_CHOICES, load_scope, range_label, since_for
from app.sources.xiaohongshu import account_snapshot as xhs_account_snapshot
from app.stages.coverage import coverage
from app.stages.xhs_collect import build_queries, default_search_name, scene_words
from app.taxonomy import domain_of, feishu_tags, scene_label, scene_order
from app.trash import RESTORE_DAYS, RESTORE_WINDOW, delete_studies, restore_studies
from app.vehicle_search import match_studies

router = APIRouter()
BEIJING = timezone(timedelta(hours=8))

TASK_LABELS = {
    "fetch_list": "翻页抓口碑列表",
    "fetch_detail": "抓口碑详情",
    "extract": "抽取体验",
    "xhs_search": "小红书搜索",
    "xhs_detail": "取小红书笔记详情",
    "xhs_screen": "小红书软广筛选",
    "theme_cell": "主题与用车场景",
    "voices": "范围与分级",
    "points": "要点归并",
    "write_card": "写卡",
    "write_idea": "写草稿和 idea",
    "relate": "与场景库比对",
    "overview": "写研究概述",
}


SOURCES = {"autohome", "xiaohongshu"}


class StudyIn(BaseModel):
    series_ids: list[int] = Field(min_length=1, max_length=20)
    autohome_ids: list[int] = Field(min_length=1, max_length=20)
    names: list[str] = Field(min_length=1, max_length=20)
    brands: list[str] = Field(default_factory=list, max_length=20)
    sources: list[str] = Field(default=["autohome"])
    # 小红书搜索用的车型名（v4.13），和 series_ids 一一对应；不填或留空用「品牌 + 车系名」
    xhs_names: list[str] = Field(default_factory=list, max_length=20)
    initiator: str | None = Field(default=None, max_length=80)
    # 研究用途（v4.16）：选填，研究库卡片上显示，例如「比亚迪 12 月商务场景输入」
    purpose: str | None = Field(default=None, max_length=80)
    # 口碑时间范围（PLAN §5.1）：近 N 年，0 或不填表示全部
    review_years: int | None = Field(default=DEFAULT_YEARS, ge=0, le=max(YEAR_CHOICES))


@router.post("")
async def create_study(body: StudyIn) -> dict:
    settings = await load_settings()
    if not settings.roles.get("extract") or not settings.roles["extract"].primary:
        raise HTTPException(status_code=503, detail="请先在设置页配置「抽取」角色的模型，否则无法启动研究")

    sources = list(dict.fromkeys(body.sources))
    if not sources or set(sources) - SOURCES:
        raise HTTPException(status_code=400, detail="来源只能是汽车之家、小红书")
    brands = body.brands + [""] * (len(body.series_ids) - len(body.brands))
    years = body.review_years or None
    since = since_for(years, datetime.now(BEIJING).date())
    xhs_names: dict[str, str] = {}
    if "xiaohongshu" in sources:
        given = body.xhs_names + [""] * (len(body.series_ids) - len(body.xhs_names))
        for sid, name, brand, alias in zip(body.series_ids, body.names, brands, given):
            alias = " ".join(alias.split())[:40]
            xhs_names[str(sid)] = alias or default_search_name(brand, name)
    async with await aconnect() as conn:
        if "xiaohongshu" in sources:
            account = await xhs_account_snapshot(conn)
            if account["state"] != "ok":
                raise HTTPException(status_code=409, detail=f"小红书账号{account['state_label']}，请先到设置页绑定")
        async with conn.transaction():
            for sid, ah_id, name, brand in zip(body.series_ids, body.autohome_ids, body.names, brands):
                await conn.execute(
                    "INSERT INTO series (id, autohome_id, name, brand) VALUES (%s,%s,%s,%s) "
                    "ON CONFLICT (autohome_id) DO UPDATE SET name=EXCLUDED.name, "
                    "brand=coalesce(nullif(EXCLUDED.brand, ''), series.brand)",
                    (sid, ah_id, name, brand or None),
                )
            # 研究号用自增序号（PLAN §6.7）：先占一个临时短号，拿到 id 后改成 R2S-{id}
            cur = await conn.execute(
                "INSERT INTO studies (short_id, initiator, purpose, series_ids, sources, model_snapshot, params_snapshot, "
                "review_years, review_since, xhs_search_names) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                (
                    "tmp-" + secrets.token_hex(6), (body.initiator or "").strip() or None,
                    " ".join((body.purpose or "").split()) or None, body.series_ids,
                    sources, json.dumps(_role_snapshot(settings)), json.dumps(settings.params),
                    years, since, json.dumps(xhs_names, ensure_ascii=False) if xhs_names else None,
                ),
            )
            study_id = (await cur.fetchone())[0]
            short_id = f"R2S-{study_id}"
            await conn.execute("UPDATE studies SET short_id=%s WHERE id=%s", (short_id, study_id))
            words = scene_words(settings.params)
            for sid in body.series_ids:
                if "autohome" in sources:
                    await conn.execute(
                        "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
                        (study_id, sid, "fetch_list", json.dumps({"page": 1})),
                    )
                if "xiaohongshu" in sources:
                    # 每款车搜「车型名 + 每个词」（PLAN §5.2 ⑥ v4.15）
                    for seq, word, query in build_queries(xhs_names[str(sid)], words):
                        cur = await conn.execute(
                            "INSERT INTO xhs_queries (study_id, series_id, seq, word, query) "
                            "VALUES (%s,%s,%s,%s,%s) RETURNING id",
                            (study_id, sid, seq, word, query),
                        )
                        (query_id,) = await cur.fetchone()
                        await conn.execute(
                            "INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,%s,%s,%s)",
                            (study_id, sid, "xhs_search", json.dumps({"query_id": query_id})),
                        )
    return {"id": study_id, "short_id": short_id}


def _role_snapshot(settings) -> dict[str, Any]:
    snap: dict[str, Any] = {}
    for role, rc in settings.roles.items():
        snap[role] = {
            "primary": rc.primary.model_name if rc.primary else None,
            "fallback": rc.fallback.model_name if rc.fallback else None,
            "thinking": rc.thinking,
        }
    return snap


async def _series_names(conn, ids: list[int]) -> dict[int, str]:
    cur = await conn.execute("SELECT id, name FROM series WHERE id = ANY(%s)", (ids,))
    return {r[0]: r[1] for r in await cur.fetchall()}


#: 研究过程的各步（和前端研究过程页签一致）；only：只有出这种结果的研究才有这一步
STAGES: list[tuple[str, tuple[str, ...], str | None]] = [
    ("抓取口碑", ("fetch_list", "fetch_detail"), None),
    ("小红书笔记", ("xhs_search", "xhs_detail", "xhs_screen"), None),
    ("抽取体验", ("extract",), None),
    ("主题与用车场景", ("theme_cell",), None),
    ("范围与分级", ("voices",), "ideas"),
    ("要点归并", ("points",), None),
    ("写卡", ("write_card",), "cards"),
    ("写草稿和 idea", ("write_idea",), "ideas"),
    ("与场景库比对", ("relate",), None),
    ("写研究概述", ("overview",), "ideas"),
]


def current_stage(tasks: dict[str, dict[str, int]], pipeline: str) -> dict[str, Any]:
    """进行中的研究走到哪一步：有任务的最靠后的一步（抓取和抽取同时在跑时算抽取）。"""
    last: dict[str, Any] = {"label": "排队中", "done": 0, "total": 0}
    for label, types, only in STAGES:
        if only and only != pipeline:
            continue
        total = sum(n for t in types for n in tasks.get(t, {}).values())
        if total:
            done = sum(tasks.get(t, {}).get(s, 0) for t in types for s in ("done", "failed"))
            last = {"label": label, "done": done, "total": total}
    return last


@router.get("")
async def list_studies() -> list[dict]:
    """研究库（v4.16）：每项研究的车型、用途、来源篇数、结果条数和各定位的分布、车主说得最多的一条、
    已标记数；进行中的研究另有走到哪一步。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, short_id, initiator, series_ids, sources, status, card_count, error_summary, "
            "created_at, updated_at, review_years, review_since, pipeline, purpose "
            "FROM studies WHERE deleted_at IS NULL ORDER BY created_at DESC LIMIT 200"
        )
        rows = await cur.fetchall()
        ids = [r[0] for r in rows]
        names = await _series_names(conn, sorted({s for r in rows for s in r[3]}))
        # 来源篇数：口径同研究进度（汽车之家是时间范围内的口碑，小红书是筛选后保留的笔记）
        cur = await conn.execute(
            """
            SELECT s.id,
                   CASE WHEN 'autohome' = ANY(s.sources) THEN (
                     SELECT count(*) FROM reviews r WHERE r.series_id = ANY(s.series_ids) AND r.platform = 'autohome'
                       AND (s.review_since IS NULL OR r.post_time >= s.review_since)) ELSE 0 END,
                   (SELECT count(*) FROM xhs_study_notes n WHERE n.study_id = s.id AND n.status = 'kept')
            FROM studies s WHERE s.id = ANY(%s)
            """,
            (ids,),
        )
        counts = {sid: (ah, xhs) for sid, ah, xhs in await cur.fetchall()}
        cur = await conn.execute(
            "SELECT study_id, main_scene, count(*) FROM cards WHERE study_id = ANY(%s) GROUP BY 1, 2", (ids,),
        )
        domains: dict[int, Counter] = {}
        for sid, scene, n in await cur.fetchall():
            domains.setdefault(sid, Counter())[domain_of(group_scene(scene))] += n
        cur = await conn.execute(
            """
            SELECT DISTINCT ON (study_id) study_id, title, owner_count FROM cards
            WHERE study_id = ANY(%s) AND kind = 'idea'
            ORDER BY study_id, (evidence_level = 'story') DESC, owner_count DESC, short_no
            """,
            (ids,),
        )
        top = {sid: {"title": title, "owners": owners} for sid, title, owners in await cur.fetchall()}
        cur = await conn.execute(
            "SELECT study_id, count(*) FROM card_marks WHERE study_id = ANY(%s) AND removed_at IS NULL GROUP BY 1",
            (ids,),
        )
        marks = dict(await cur.fetchall())
        active = [r[0] for r in rows if r[5] in ("pending", "running")]
        cur = await conn.execute(
            "SELECT study_id, task_type, status, count(*) FROM tasks WHERE study_id = ANY(%s) GROUP BY 1, 2, 3",
            (active,),
        )
        tasks: dict[int, dict[str, dict[str, int]]] = {}
        for sid, tt, ts, n in await cur.fetchall():
            tasks.setdefault(sid, {}).setdefault(tt, {})[ts] = n
    order = ["工作", "家庭", "个人", "通用"]
    return [
        {
            "id": r[0], "short_id": r[1], "initiator": r[2], "purpose": r[13], "series_ids": r[3],
            "series": [names.get(s, str(s)) for s in r[3]], "sources": r[4], "status": r[5],
            "card_count": r[6], "error_summary": r[7], "created_at": r[8], "updated_at": r[9],
            "review_range": range_label(r[10], r[11]), "review_years": r[10], "pipeline": r[12],
            "reviews": {"autohome": counts.get(r[0], (0, 0))[0], "xiaohongshu": counts.get(r[0], (0, 0))[1]},
            "domains": [{"domain": d, "count": domains.get(r[0], Counter())[d]} for d in order],
            "top": top.get(r[0]),
            "marked": marks.get(r[0], 0),
            "stage": current_stage(tasks.get(r[0], {}), r[12]) if r[0] in active else None,
        }
        for r in rows
    ]


class StudyIdsIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)


class DeleteIn(StudyIdsIn):
    # 谁删的：这台浏览器的称呼和随机代号（同标记人，PLAN §7.9）
    name: str = Field(default="", max_length=20)
    code: str = Field(default="", max_length=32)


async def _brief(conn, ids: list[int]) -> list[dict[str, Any]]:
    """研究的一行简介（确认框、最近删除用）：车型、范围、时间、结果条数。"""
    cur = await conn.execute(
        "SELECT id, short_id, series_ids, status, card_count, pipeline, created_at, review_years, review_since, "
        "deleted_at, deleted_by FROM studies WHERE id = ANY(%s) ORDER BY created_at DESC",
        (ids,),
    )
    rows = await cur.fetchall()
    names = await _series_names(conn, sorted({s for r in rows for s in r[2]}))
    return [
        {"id": r[0], "short_id": r[1], "series": [names.get(x, str(x)) for x in r[2]], "status": r[3],
         "card_count": r[4], "pipeline": r[5], "created_at": r[6], "review_range": range_label(r[7], r[8]),
         "review_years": r[7], "deleted_at": r[9], "deleted_by": r[10],
         "purge_at": r[9] + RESTORE_WINDOW if r[9] else None}
        for r in rows
    ]


@router.post("/delete-preview")
async def delete_preview(body: StudyIdsIn) -> dict:
    """删除确认框（v4.18）：每项研究的简介、入库候选标记几条（其中几条没导出过）、是不是还在研究。"""
    async with await aconnect() as conn:
        items = await _brief(conn, body.ids)
        cur = await conn.execute(
            "SELECT study_id, count(*), count(*) FILTER (WHERE exported_at IS NULL) FROM card_marks "
            "WHERE study_id = ANY(%s) AND removed_at IS NULL GROUP BY 1",
            (body.ids,),
        )
        marks = {sid: (n, fresh) for sid, n, fresh in await cur.fetchall()}
    for it in items:
        n, fresh = marks.get(it["id"], (0, 0))
        it.update({"marks": n, "unexported": fresh, "active": it["status"] in ("pending", "running")})
    return {"items": [it for it in items if it["deleted_at"] is None], "restore_days": RESTORE_DAYS}


@router.post("/delete")
async def delete_studies_api(body: DeleteIn) -> dict:
    """删除研究（v4.18）：谁都能删，放进最近删除，3 天内谁都能恢复；还在研究的停下。"""
    async with await aconnect() as conn:
        deleted = await delete_studies(conn, body.ids, marker_label(body.name.strip(), body.code.strip()))
    return {"deleted": deleted, "restore_days": RESTORE_DAYS}


@router.post("/restore")
async def restore_studies_api(body: StudyIdsIn) -> dict:
    async with await aconnect() as conn:
        restored = await restore_studies(conn, body.ids)
    return {"restored": restored}


@router.get("/deleted")
async def deleted_studies() -> dict:
    """最近删除（v4.18）：3 天以内删掉的，新删的在前。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id FROM studies WHERE deleted_at IS NOT NULL AND deleted_at > now() - %s", (RESTORE_WINDOW,),
        )
        items = await _brief(conn, [r[0] for r in await cur.fetchall()])
    items.sort(key=lambda it: it["deleted_at"], reverse=True)
    return {"items": items, "restore_days": RESTORE_DAYS}


@router.get("/search")
async def search_studies(q: str = Query(..., max_length=60)) -> dict:
    """研究库搜索（v4.14）：返回对上的研究 id。车型按车型搜索的规则（品牌、片段、拼音、别名），另按编号、发起人、
    研究用途（v4.16）。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, short_id, initiator, series_ids, purpose FROM studies WHERE deleted_at IS NULL "
            "ORDER BY created_at DESC LIMIT 200"
        )
        rows = await cur.fetchall()
        cur = await conn.execute(
            "SELECT id, name, brand FROM series WHERE id = ANY(%s)", (sorted({s for r in rows for s in r[3]}),),
        )
        series = {sid: (sid, name, brand) for sid, name, brand in await cur.fetchall()}
    studies = [
        {"id": r[0], "short_id": r[1], "initiator": r[2], "purpose": r[4],
         "series": [series[s] for s in r[3] if s in series]}
        for r in rows
    ]
    return {"query": q.strip(), "ids": match_studies(q, studies), "total": len(studies)}


@router.get("/{study_id}/progress")
async def study_progress(study_id: int) -> dict:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, short_id, status, series_ids, sources, created_at, initiator, card_count, "
            "error_summary, stage_notes, pipeline, purpose, deleted_at, deleted_by FROM studies WHERE id=%s",
            (study_id,),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "研究不存在")
        (s_id, short_id, status, series_ids, sources, created_at, initiator, card_count, error_summary, notes,
         pipeline, purpose, deleted_at, deleted_by) = row

        cur = await conn.execute(
            "SELECT task_type, status, count(*) FROM tasks WHERE study_id=%s GROUP BY task_type, status",
            (study_id,),
        )
        task_counts: dict[str, dict[str, int]] = {}
        for tt, ts, cnt in await cur.fetchall():
            task_counts.setdefault(tt, {})[ts] = cnt
        cur = await conn.execute(
            "SELECT task_type, last_error FROM tasks WHERE study_id=%s AND status='failed' "
            "ORDER BY finished_at DESC NULLS LAST LIMIT 5",
            (study_id,),
        )
        failures = [{"task": TASK_LABELS.get(t, t), "error": e} for t, e in await cur.fetchall()]

        scope = await load_scope(conn, study_id)
        where, params = scope.sql()
        # 列表里见到的全部口碑 / 时间范围内的口碑 / 范围内已抽取的口碑
        # 这三个数只算汽车之家；小红书的进度另见 xhs
        cur = await conn.execute(
            f"SELECT count(*), count(*) FILTER (WHERE {where}) FROM reviews r "
            "WHERE r.series_id = ANY(%s) AND r.platform = 'autohome'",
            params + [series_ids],
        )
        listed_count, review_count = await cur.fetchone()
        cur = await conn.execute(
            "SELECT count(DISTINCT e.review_id) FROM extractions e JOIN reviews r ON r.id=e.review_id "
            f"WHERE {where} AND r.platform = 'autohome' AND e.result IS NOT NULL",
            params,
        )
        extracted_count = (await cur.fetchone())[0]
        names = await _series_names(conn, series_ids)
        xhs = await study_xhs_progress(conn, study_id) if "xiaohongshu" in (sources or []) else None

    return {
        "id": s_id, "short_id": short_id, "status": status, "created_at": created_at, "initiator": initiator,
        "purpose": purpose,
        # 删除（v4.18）：放在最近删除里的研究照样能打开，页面上写谁删的、还能不能恢复
        "deleted": {"at": deleted_at, "by": deleted_by, "restorable": deleted_at + RESTORE_WINDOW > datetime.now(timezone.utc)}
        if deleted_at else None,
        "series": [names.get(s, str(s)) for s in series_ids],
        "review_range": range_label(scope.years, scope.since), "review_since": scope.since,
        "reviews_listed": listed_count, "reviews_fetched": review_count, "reviews_extracted": extracted_count,
        "card_count": card_count, "error_summary": error_summary, "notes": notes or {},
        # 出什么（v4.15）：ideas 座舱 idea | cards 场景卡（v4.14 及以前发起的研究）
        "pipeline": pipeline,
        "tasks": task_counts, "task_labels": TASK_LABELS, "failures": failures,
        "sources": sources, "xhs": xhs,
    }


def search_terms(q: str | None) -> list[str]:
    """关键词：空格分隔（全角空格也算），表示同时包含；最多 10 个，去重。"""
    terms: list[str] = []
    for t in (q or "").replace("\u3000", " ").split():
        if t not in terms:
            terms.append(t[:50])
    return terms[:10]


# 搜索范围：触点名、各环节概括、原文引文（PLAN §10.3）。用 jsonb_path 拼文本，比逐个展开节点快一个数量级
# （ES8 3.3 万条体验约 0.1 秒）；按子串匹配、不区分大小写，用户输入不进 LIKE 模式，不用转义
_SEARCH_TEXT = """lower(concat_ws(' ', exp->>'touchpoint',
    jsonb_path_query_array(exp, '$.nodes[*].text')::text,
    jsonb_path_query_array(exp, '$.nodes[*].quote')::text))"""


@router.get("/{study_id}/experiences")
async def study_experiences(
    study_id: int, polarity: str | None = None, q: str | None = None,
    theme: str | None = None, point: str | None = None, limit: int = 100, offset: int = 0,
) -> dict:
    terms = search_terms(q)
    async with await aconnect() as conn:
        scope = await load_scope(conn, study_id)
        if scope is None:
            raise HTTPException(404, "研究不存在")
        where, params = scope.sql()
        filters = [where, "e.result IS NOT NULL"]
        # 出 idea 的研究（v4.15）：不属于座舱里的事的体验不列出来，研究进度页另有"已过滤"清单
        filters.append(
            "NOT EXISTS (SELECT 1 FROM experiences o WHERE o.study_id = %s AND o.extraction_id = e.id "
            "AND o.exp_no = t.ord - 1 AND o.in_scope = false)"
        )
        params.append(study_id)
        if polarity:
            filters.append("exp->>'polarity' = %s")
            params.append(polarity)
        for t in terms:
            filters.append("strpos(st.text, lower(%s)) > 0")
            params.append(t)
        if theme:
            # 主题、要点是研究里展开的体验（experiences）上的：按"抽取结果 + 第几个体验"找回来（主题总览跳过来时用）
            match = "x.study_id = %s AND x.extraction_id = e.id AND x.exp_no = t.ord - 1 AND x.theme = %s"
            params += [study_id, theme]
            if point:
                match += " AND coalesce(x.point, x.aspect, x.touchpoint) = %s"
                params.append(point)
            filters.append(f"EXISTS (SELECT 1 FROM experiences x WHERE {match})")
        from_sql = f"""
            FROM extractions e
            JOIN reviews r ON r.id = e.review_id
            CROSS JOIN LATERAL jsonb_array_elements(e.result) WITH ORDINALITY AS t(exp, ord)
            {"CROSS JOIN LATERAL (SELECT " + _SEARCH_TEXT + " AS text) st" if terms else ""}
            WHERE {" AND ".join(filters)}
        """
        cur = await conn.execute(
            f"""
            SELECT e.id, r.show_id, r.spec_name, r.syear, r.post_time, r.series_id, r.platform, r.xhs_token, exp
            {from_sql}
            ORDER BY r.post_time DESC NULLS LAST, e.id
            LIMIT %s OFFSET %s
            """,
            params + [max(1, min(limit, 500)), max(0, offset)],
        )
        items = []
        for (extraction_id, show_id, spec_name, syear, post_time, series_id, platform, xhs_token,
             exp) in await cur.fetchall():
            items.append({
                "extraction_id": extraction_id, "show_id": show_id, "spec_name": spec_name, "syear": syear,
                "post_time": str(post_time) if post_time else None, "series_id": series_id,
                "platform": PLATFORM_NAMES.get(platform, platform), "url": review_url(platform, show_id, xhs_token),
                **exp,
            })
        cur = await conn.execute(f"SELECT count(*) {from_sql}", params)
        total = (await cur.fetchone())[0]
    return {"total": total, "limit": limit, "offset": offset, "terms": terms, "theme": theme, "point": point,
            "items": items}


# ── 场景卡列表（PLAN §7.3、§7.6） ──────────────────────────────────────────────

def _first_paragraph(story: str | None) -> str:
    paras = [p.strip() for p in (story or "").split("\n\n") if p.strip()]
    body = paras[1:] if paras and paras[0].startswith("[") else paras
    return body[0] if body else ""


async def load_card_list(conn, study_ids: list[int]) -> tuple[list[dict[str, Any]], dict[str, Any], Counter]:
    """几个研究的卡面条目（单个研究和合并查看共用），按研究、卡号排。

    另外返回按主题分组时的标题行（大类、提及车主数，主题总览同口径；几个研究里同名的主题并成一个、
    车主数相加）和来源分段的引文条数。"""
    cur = await conn.execute(
        """
        SELECT c.id, c.card_no, c.short_no, c.polarity, c.direction, c.theme, c.point, c.title, c.card_type,
               c.product_subcategory, c.category, c.positioning, c.main_scene, c.sub_scene, c.stage, c.value_theme,
               c.user_value, c.story, c.insight, c.review_count, c.owner_count, c.counter_count, c.relation,
               c.relation_refs, c.issues, c.point_owner_count, c.scene_note, c.study_id, st.short_id,
               c.kind, c.need, c.solutions, coalesce(d.direction, c.agent_direction), c.evidence_level,
               c.also_scenes, c.eval_count, d.direction IS NOT NULL
        FROM cards c JOIN studies st ON st.id = c.study_id
        LEFT JOIN idea_directions d ON d.study_id = c.study_id AND d.ident = c.ident
        WHERE c.study_id = ANY(%s) ORDER BY c.study_id, c.short_no
        """,
        (study_ids,),
    )
    rows = await cur.fetchall()
    cur = await conn.execute(
        """
        SELECT e.theme, coalesce(t.category, '其他'),
               count(DISTINCT coalesce(r.author_id, r.username, 'review:' || r.id))
        FROM experiences e JOIN reviews r ON r.id = e.review_id
        LEFT JOIN study_themes t ON t.study_id = e.study_id AND t.theme = e.theme
        WHERE e.study_id = ANY(%s)
          AND EXISTS (SELECT 1 FROM cards c WHERE c.study_id = e.study_id AND c.theme = e.theme)
        GROUP BY e.study_id, 1, 2 ORDER BY e.study_id
        """,
        (study_ids,),
    )
    themes: dict[str, dict[str, Any]] = {}
    for theme, cat, owners in await cur.fetchall():
        if theme in themes:
            themes[theme]["owners"] += owners
        else:
            themes[theme] = {"category": cat, "owners": owners}
    cur = await conn.execute(
        "SELECT cv.card_id, cv.series_id, s.name, cv.review_count FROM card_vehicles cv "
        "JOIN series s ON s.id = cv.series_id JOIN cards c ON c.id = cv.card_id "
        "WHERE c.study_id = ANY(%s) ORDER BY cv.review_count DESC, s.name",
        (study_ids,),
    )
    vehicles: dict[int, list[dict[str, Any]]] = {}
    for card_id, sid, name, reviews in await cur.fetchall():
        vehicles.setdefault(card_id, []).append({"series_id": sid, "name": name, "reviews": reviews})
    cur = await conn.execute(
        """
        SELECT rs.name, count(*) FROM card_evidence ce
        JOIN cards c ON c.id = ce.card_id
        JOIN experience_nodes en ON en.id = ce.experience_node_id
        JOIN review_sections rs ON rs.review_id = ce.review_id AND rs.seq = en.section_seq
        WHERE c.study_id = ANY(%s) AND ce.kind='support'
        GROUP BY rs.name
        """,
        (study_ids,),
    )
    sections = Counter({name: n for name, n in await cur.fetchall()})
    platforms = await load_platform_owners(conn, [r[0] for r in rows])

    items = []
    for r in rows:
        note = r[26] or {}
        basis = note.get("basis") or []
        scene = group_scene(r[12])  # v4.10 前"场景未说明"的卡（场景为空）归通用组
        items.append({
            "id": r[0], "no": r[1], "short_no": r[2], "short": short_label(r[2]), "polarity": r[3],
            "direction": r[4], "theme": r[5], "point": r[6], "point_owners": r[25], "title": r[7], "type": r[8],
            "product_subcategory": r[9], "category": r[10], "positioning": r[11], "domain": domain_of(scene),
            "scene": scene, "no_scene": no_scene(r[12], note, r[20]),
            "scene_basis": basis_label(basis[0]) if basis else None,
            # 场景卡（v4.11）包含的要点，车主多的在前
            "points": note.get("points") or None,
            "main_scene": r[12], "main_scene_label": scene_label(r[12]), "sub_scene": r[13], "stage": r[14],
            "value_theme": r[15], "user_value": r[16], "story_preview": _first_paragraph(r[17]), "insight": r[18],
            "review_count": r[19], "owner_count": r[20], "counter_count": r[21], "relation": r[22],
            "relation_refs": r[23], "issue_count": len(r[24] or []), "vehicles": vehicles.get(r[0], []),
            # 来源构成（v4.13）：各平台的车主数
            "sources": platforms.get(r[0], []),
            "study_id": r[27], "study_short": r[28],
            # 座舱 idea（v4.15）：用户需求 + 解法、3.0 方向（用户改过的优先）、证据（有故事 / 只有线索）
            "kind": r[29], "need": r[30], "solutions": r[31] or [], "agent_direction": r[32],
            "evidence_level": r[33], "also_scenes": r[34] or [], "eval_count": r[35], "direction_changed": r[36],
        })
    # 座舱 idea 的长条右栏（v4.17）：最多 2 条车主原声，只铺高亮部分
    idea_ids = [i["id"] for i in items if i["kind"] == "idea"]
    previews = await load_voices(conn, idea_ids, support=2, counter=0) if idea_ids else {}
    for item in items:
        if item["kind"] == "idea":
            item["voice_preview"] = [
                {"pieces": v["pieces"], "vehicle": v["vehicle"], "platform": PLATFORM_NAMES.get(v["platform"], v["platform"]),
                 "title": v["title"] or None}
                for v in previews.get(item["id"], {}).get("support", []) if v["pieces"]
            ]
    return items, themes, sections


async def load_topics(conn, study_ids: list[int]) -> list[dict[str, Any]]:
    """话题小结（v4.15）：评价级按主题汇总，Idea 页底部默认收起。"""
    cur = await conn.execute(
        "SELECT t.study_id, st.short_id, t.theme, t.category, t.summary, t.owners, t.positive, t.negative, t.quotes "
        "FROM topic_summaries t JOIN studies st ON st.id = t.study_id "
        "WHERE t.study_id = ANY(%s) ORDER BY t.study_id, t.sort_order",
        (study_ids,),
    )
    return [
        {"study_id": a, "study_short": b, "theme": c, "category": d, "summary": e, "owners": f, "positive": g,
         "negative": h, "quotes": [{**q, "platform": PLATFORM_NAMES.get(q.get("platform"), q.get("platform"))}
                                   for q in (i or [])]}
        for a, b, c, d, e, f, g, h, i in await cur.fetchall()
    ]


async def card_list_payload(items: list[dict[str, Any]], themes: dict[str, Any], sections: Counter) -> dict[str, Any]:
    """卡片列表接口里和「哪几个研究」无关的部分。"""
    vehicle_options: Counter[tuple[int, str]] = Counter()
    for item in items:
        for v in item["vehicles"]:
            vehicle_options[(v["series_id"], v["name"])] += 1
    settings = await load_settings()
    return {
        "total": len(items),
        "items": items,
        "themes": themes,
        "visible_points": max(1, param_int(settings.params, "theme_visible_points", 10)),
        # 按场景分组的顺序：工作、家庭、个人在前，通用最后（PLAN §7.3 v4.10）
        "scene_order": scene_order(list(feishu_tags()["main_scenes"])),
        "vehicles": [{"series_id": sid, "name": name, "cards": n} for (sid, name), n in vehicle_options.most_common()],
        "coverage": coverage(items, sections),
    }


@router.get("/{study_id}/cards")
async def study_cards(
    study_id: int,
    polarity: str | None = None,
    vehicle: list[int] = Query(default=[]),
    relation: str | None = None,
    platform: str | None = Query(default=None, pattern="^(xiaohongshu|autohome)$"),
) -> dict:
    async with await aconnect() as conn:
        cur = await conn.execute(
            "SELECT id, short_id, status, stage_notes, series_ids, pipeline FROM studies WHERE id=%s", (study_id,),
        )
        study = await cur.fetchone()
        if not study:
            raise HTTPException(404, "研究不存在")
        all_items, themes, sections = await load_card_list(conn, [study_id])
        topics = await load_topics(conn, [study_id]) if study[5] == "ideas" else []

    def keep(item: dict[str, Any]) -> bool:
        if polarity and item["polarity"] != polarity and item["direction"] != polarity:
            return False
        if relation and item["relation"] != relation:
            return False
        if vehicle and not any(v["series_id"] in vehicle for v in item["vehicles"]):
            return False
        # 平台：有小红书证据的卡 / 只有汽车之家证据的卡
        has_xhs = any(p["platform"] == "xiaohongshu" for p in item["sources"])
        if platform == "xiaohongshu" and not has_xhs or platform == "autohome" and has_xhs:
            return False
        return True

    payload = await card_list_payload(all_items, themes, sections)
    payload["items"] = [i for i in all_items if keep(i)]
    return {
        "study": {"id": study[0], "short_id": study[1], "status": study[2], "pipeline": study[5]},
        **payload, "notes": study[3] or {}, "pipeline": study[5], "topics": topics,
    }


@router.get("/{study_id}/filtered")
async def study_filtered(study_id: int, per_reason: int = Query(30, ge=1, le=200)) -> dict:
    """被挡在外面的原声（v4.15）：不属于座舱里的事的体验，按原因分组，用来抽查有没有误杀。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            """
            SELECT coalesce(e.out_reason, '其他'), e.id, e.review_id, e.theme, n.quote, s.name, r.spec_name, r.post_time,
                   r.platform, r.show_id, r.xhs_token
            FROM experiences e
            JOIN reviews r ON r.id = e.review_id
            JOIN series s ON s.id = e.series_id
            JOIN LATERAL (SELECT quote FROM experience_nodes x WHERE x.experience_id = e.id AND x.role = '体验'
                          ORDER BY x.section_seq, x.start_pos LIMIT 1) n ON true
            WHERE e.study_id = %s AND e.in_scope = false
            ORDER BY 1, r.post_time DESC NULLS LAST, e.id
            """,
            (study_id,),
        )
        rows = await cur.fetchall()
    groups: dict[str, dict[str, Any]] = {}
    for reason, exp_id, review_id, theme, quote, series, spec, posted, platform, show_id, token in rows:
        g = groups.setdefault(reason, {"reason": reason, "count": 0, "items": []})
        g["count"] += 1
        if len(g["items"]) < per_reason:
            g["items"].append({
                "experience_id": exp_id, "review_id": review_id, "theme": theme, "quote": quote, "vehicle": series,
                "spec": spec, "date": posted, "platform": PLATFORM_NAMES.get(platform, platform),
                "url": review_url(platform, show_id, token),
            })
    ordered = sorted(groups.values(), key=lambda g: -g["count"])
    return {"total": len(rows), "reasons": ordered}


# ── 勾选导出（PLAN §7.7、§11） ────────────────────────────────────────────────

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _attachment(data: bytes, filename: str, media_type: str) -> Response:
    ascii_name = "export" + filename[filename.rfind("."):]
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    return Response(content=data, media_type=media_type, headers={"Content-Disposition": disposition})


def export_response(selected: list[dict[str, Any]], format: str, kind: str, nickname: bool, stem: str) -> Response:
    """勾选导出的文件（单个研究和合并查看共用）：补证据卡不进主表，单独成追加证据清单。"""
    if not selected:
        raise HTTPException(400, "没有可导出的场景卡")
    new_cards, evidence_cards = split_cards(selected)
    if format == "json":
        return _attachment(stories_json(new_cards, nickname), f"{stem}_stories.json", "application/json")
    main = (main_headers(nickname), [card_row(c, nickname) for c in new_cards])
    extra = (append_headers(nickname), [r for c in evidence_cards for r in append_rows(c, nickname)])
    if format == "csv":
        headers, rows = main if kind == "cards" else extra
        name = f"{stem}{'' if kind == 'cards' else '_追加证据清单'}.csv"
        return _attachment(to_csv(headers, rows), name, "text/csv; charset=utf-8")
    return _attachment(to_xlsx([("场景卡", *main), ("追加证据清单", *extra)]), f"{stem}.xlsx", XLSX_TYPE)


@router.get("/{study_id}/export")
async def export_cards(
    study_id: int,
    format: str = Query("xlsx", pattern="^(csv|xlsx|json)$"),
    kind: str = Query("cards", pattern="^(cards|append)$"),
    cards: str = "",
    nickname: bool = False,
) -> Response:
    ids = [int(x) for x in cards.split(",") if x.strip().isdigit()]
    async with await aconnect() as conn:
        cur = await conn.execute("SELECT short_id FROM studies WHERE id=%s", (study_id,))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "研究不存在")
        selected = await load_cards(conn, study_id, ids or None)
    return export_response(selected, format, kind, nickname, f"口碑场景卡_{row[0]}")
