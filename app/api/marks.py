"""卡片标记与入库候选 API（PLAN §7.9 v4.12）。

- 标记 / 取消 / 撤销 / 确认重算后的变化：谁都能做，不需要口令；所有人看到同一份。
- 入库候选列表：筛选、排序、各筛选项的数量都在这里算，页面一次只取 100 行。
  全部有效标记先用一条轻量查询取回来（每研究上限 100 张，按 30 个研究算是 3000 行），在内存里筛选和计数，
  再只给这一批的 100 行补故事等大字段。
- 入库候选导出：和页面同一套筛选、同一个顺序；原卡不在了的标记没有内容可导，写进「导出说明」。
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.studies import XLSX_TYPE, _attachment, _first_paragraph
from app.db import aconnect
from app.export import (
    BEIJING, append_headers, append_rows, card_row, load_cards, main_headers, missing_required, point_text,
    split_cards, time_text, to_xlsx,
)
from app.marks import BUSY_SQL, MARK_LIMIT, ensure_idents, lock_and_count, mark_state, marker_label
from app.scenes import group_scene
from app.taxonomy import feishu_tags, scene_order

router = APIRouter()
PAGE_SIZE = 100
NAME_MAX = 20

STATE_LABELS = {"ok": "正常", "changed": "重算后有变化", "gone": "原卡不在了", "pending": "研究重算中"}
TIME_LABELS = {"today": "今天", "7": "近 7 天", "30": "近 30 天"}
RELATIONS = ["新卡", "有相关", "补证据"]
# 排序：键 → (名称, 默认是否倒序)
SORTS = {
    "marked": ("标记时间", True), "reviews": ("口碑数", True), "study": ("研究编号", False),
    "scene": ("用车场景", False), "vehicle": ("来源车型", False),
}


class Operator(BaseModel):
    name: str = Field(default="", max_length=60)                       # 自愿填写的称呼
    code: str = Field(default="", pattern=r"^[0-9a-zA-Z]{0,32}$")      # 浏览器随机代号


class MarkIn(Operator):
    card_ids: list[int] = Field(min_length=1, max_length=500)


class RemoveIn(BaseModel):
    mark_ids: list[int] = Field(default_factory=list, max_length=5000)
    card_ids: list[int] = Field(default_factory=list, max_length=5000)


class MarkIdsIn(BaseModel):
    mark_ids: list[int] = Field(min_length=1, max_length=5000)


async def _short_ids(conn, study_ids: list[int]) -> list[dict[str, Any]]:
    cur = await conn.execute("SELECT id, short_id FROM studies WHERE id = ANY(%s) ORDER BY id", (study_ids,))
    return [{"id": r[0], "short_id": r[1]} for r in await cur.fetchall()]


# ── 标记、取消、撤销 ─────────────────────────────────────────────────────────

@router.post("")
async def add_marks(body: MarkIn) -> dict:
    """标记一张或几张卡。已经标过的不动（记的是先点的那位）；研究标满了的拒绝。"""
    name = body.name.strip()[:NAME_MAX]
    ids = list(dict.fromkeys(body.card_ids))
    marked: list[int] = []
    already: list[int] = []
    rejected: list[int] = []
    full: set[int] = set()
    async with await aconnect() as conn:
        cur = await conn.execute("SELECT DISTINCT study_id FROM cards WHERE id = ANY(%s)", (ids,))
        study_ids = sorted(r[0] for r in await cur.fetchall())
        if not study_ids:
            raise HTTPException(409, "这张卡不在了（研究可能刚重算过），刷新后再试")
        await ensure_idents(conn, study_ids)
        try:
            async with conn.transaction():
                counts = await lock_and_count(conn, study_ids)
                cur = await conn.execute(
                    "SELECT id, study_id, ident, card_no, title, main_scene, theme FROM cards "
                    "WHERE id = ANY(%s) AND ident IS NOT NULL",
                    (ids,),
                )
                cards = {r[0]: r[1:] for r in await cur.fetchall()}
                cur = await conn.execute(
                    "SELECT study_id, ident, id, removed_at FROM card_marks WHERE study_id = ANY(%s)", (study_ids,),
                )
                existing = {(r[0], r[1]): (r[2], r[3]) for r in await cur.fetchall()}
                for card_id in ids:
                    if card_id not in cards:
                        continue
                    study_id, ident, card_no, title, main_scene, theme = cards[card_id]
                    found = existing.get((study_id, ident))
                    if found and found[1] is None:
                        already.append(card_id)
                        continue
                    if counts[study_id] >= MARK_LIMIT:
                        rejected.append(card_id)
                        full.add(study_id)
                        continue
                    snap = (card_id, card_no, title or "", main_scene, theme, name, body.code)
                    if found:  # 取消过的重新标：算一次新的标记
                        await conn.execute(
                            "UPDATE card_marks SET card_id=%s, snap_no=%s, snap_title=%s, snap_scene=%s, "
                            "snap_theme=%s, marker_name=%s, marker_code=%s, marked_at=now(), exported_at=NULL, "
                            "change=NULL, change_from=NULL, removed_at=NULL WHERE id=%s",
                            (*snap, found[0]),
                        )
                    else:
                        await conn.execute(
                            "INSERT INTO card_marks (study_id, ident, card_id, snap_no, snap_title, snap_scene, "
                            "snap_theme, marker_name, marker_code) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                            (study_id, ident, *snap),
                        )
                    existing[(study_id, ident)] = (found[0] if found else 0, None)
                    counts[study_id] += 1
                    marked.append(card_id)
        except psycopg.errors.ForeignKeyViolation:
            # 研究正好在重算：卡刚被删掉
            raise HTTPException(409, "研究正在重算，稍后再试") from None
        full_studies = await _short_ids(conn, sorted(full)) if full else []
    return {"marked": marked, "already": already, "rejected": rejected, "limit": MARK_LIMIT,
            "full_studies": full_studies}


@router.post("/remove")
async def remove_marks(body: RemoveIn) -> dict:
    """取消标记（按标记 id 或卡 id）。留一天供撤销，过后清掉。"""
    if not body.mark_ids and not body.card_ids:
        raise HTTPException(400, "没有要取消的标记")
    async with await aconnect() as conn:
        cur = await conn.execute(
            "UPDATE card_marks SET removed_at=now() WHERE removed_at IS NULL "
            "AND (id = ANY(%s) OR card_id = ANY(%s)) RETURNING id",
            (body.mark_ids, body.card_ids),
        )
        removed = [r[0] for r in await cur.fetchall()]
        await conn.execute("DELETE FROM card_marks WHERE removed_at < now() - interval '1 day'")
    return {"removed": removed}


@router.post("/restore")
async def restore_marks(body: MarkIdsIn) -> dict:
    """撤销刚才的取消：标记原样回来（标记人、标记时间、上次导出时间都不变）。"""
    restored: list[int] = []
    rejected: list[int] = []
    async with await aconnect() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "SELECT DISTINCT study_id FROM card_marks WHERE id = ANY(%s) AND removed_at IS NOT NULL",
                (body.mark_ids,),
            )
            study_ids = sorted(r[0] for r in await cur.fetchall())
            counts = await lock_and_count(conn, study_ids)
            cur = await conn.execute(
                "SELECT id, study_id FROM card_marks WHERE id = ANY(%s) AND removed_at IS NOT NULL ORDER BY id",
                (body.mark_ids,),
            )
            for mark_id, study_id in await cur.fetchall():
                if counts[study_id] >= MARK_LIMIT:
                    rejected.append(mark_id)
                    continue
                await conn.execute("UPDATE card_marks SET removed_at=NULL WHERE id=%s", (mark_id,))
                counts[study_id] += 1
                restored.append(mark_id)
    return {"restored": restored, "rejected": rejected, "limit": MARK_LIMIT}


@router.post("/ack")
async def ack_marks(body: MarkIdsIn) -> dict:
    """「知道了」：重算后的变化提示看过了。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            "UPDATE card_marks SET change=NULL, change_from=NULL WHERE id = ANY(%s) AND change IS NOT NULL "
            "RETURNING id",
            (body.mark_ids,),
        )
        return {"acked": [r[0] for r in await cur.fetchall()]}


# ── 标记数量、某几个研究的标记（卡片列表上的书签） ─────────────────────────────

_ATTENTION = f"((m.card_id IS NULL AND NOT {BUSY_SQL}) OR (m.card_id IS NOT NULL AND m.change IS NOT NULL))"


@router.get("/summary")
async def marks_summary() -> dict:
    """导航上的数字：一共标了多少张；有多少张需要看一下（重算后有变化、原卡不在了）。"""
    async with await aconnect() as conn:
        cur = await conn.execute(
            f"SELECT count(*), count(*) FILTER (WHERE {_ATTENTION}) "
            "FROM card_marks m JOIN studies st ON st.id = m.study_id WHERE m.removed_at IS NULL AND st.deleted_at IS NULL"
        )
        total, attention = await cur.fetchone()
    return {"total": total, "attention": attention}


@router.get("/by-study")
async def marks_by_study(studies: str = "") -> dict:
    ids = list(dict.fromkeys(int(x) for x in studies.split(",") if x.strip().isdigit()))[:50]
    out: dict[str, dict[str, int]] = {str(i): {"count": 0, "gone": 0, "changed": 0} for i in ids}
    marks: list[dict[str, Any]] = []
    if ids:
        async with await aconnect() as conn:
            await ensure_idents(conn, ids)
            cur = await conn.execute(
                f"""
                SELECT m.id, m.card_id, m.study_id, m.marker_name, m.marker_code, m.marked_at, m.change,
                       m.change_from, {BUSY_SQL}
                FROM card_marks m JOIN studies st ON st.id = m.study_id
                WHERE m.study_id = ANY(%s) AND m.removed_at IS NULL ORDER BY m.id
                """,
                (ids,),
            )
            for mark_id, card_id, study_id, name, code, marked_at, change, change_from, busy in await cur.fetchall():
                stats = out[str(study_id)]
                stats["count"] += 1
                state = mark_state(card_id, change, busy)
                if state in ("gone", "changed"):
                    stats[state] += 1
                if card_id is not None:
                    marks.append({
                        "id": mark_id, "card_id": card_id, "study_id": study_id, "name": name, "code": code,
                        "label": marker_label(name, code), "marked_at": marked_at, "change": change,
                        "change_from": change_from,
                    })
    return {"limit": MARK_LIMIT, "studies": out, "marks": marks}


# ── 入库候选列表 ─────────────────────────────────────────────────────────────

class MarkFilter(BaseModel):
    veh: int | None = None            # 来源车型（series_id）
    study: int | None = None
    scene: str | None = None          # 用车场景
    rel: str | None = None            # 与场景库：新卡 | 有相关 | 补证据
    t: str | None = Field(default=None, pattern="^(today|7|30)$")
    since: date | None = None         # 自己选的起止日期（北京时间），含当天
    until: date | None = None
    by: str | None = None             # 标记人：称呼，或 "#浏览器代号"
    state: str | None = Field(default=None, pattern="^(ok|changed|gone|pending|attention)$")
    new: bool = False                 # 只看还没导出过的
    sort: str = Field(default="marked", pattern="^(marked|reviews|study|scene|vehicle)$")
    dir: str | None = Field(default=None, pattern="^(asc|desc)$")


DIMENSIONS = ("veh", "study", "scene", "rel", "time", "by", "state", "new")


def _marker_key(name: str, code: str) -> str:
    return name or f"#{code}"


async def _load_rows(conn) -> list[dict[str, Any]]:
    """全部有效标记，带筛选、排序要用的轻量字段。"""
    cur = await conn.execute(
        f"""
        SELECT m.id, m.card_id, m.study_id, st.short_id, st.series_ids, m.snap_no, m.snap_title, m.snap_scene,
               m.snap_theme, m.marker_name, m.marker_code, m.marked_at, m.exported_at, m.change, m.change_from,
               {BUSY_SQL}, c.card_no, c.main_scene, c.relation, c.review_count, c.owner_count, c.title, c.theme,
               c.polarity, c.direction, c.value_theme, c.point
        FROM card_marks m JOIN studies st ON st.id = m.study_id LEFT JOIN cards c ON c.id = m.card_id
        WHERE m.removed_at IS NULL AND st.deleted_at IS NULL  -- 删掉的研究的标记不显示，恢复后一起回来（v4.18）
        """
    )
    rows = await cur.fetchall()
    card_ids = [r[1] for r in rows if r[1] is not None]
    vehicles: dict[int, list[dict[str, Any]]] = {}
    if card_ids:
        cur = await conn.execute(
            "SELECT cv.card_id, cv.series_id, s.name, cv.review_count FROM card_vehicles cv "
            "JOIN series s ON s.id = cv.series_id WHERE cv.card_id = ANY(%s) ORDER BY cv.review_count DESC, s.name",
            (card_ids,),
        )
        for card_id, sid, name, reviews in await cur.fetchall():
            vehicles.setdefault(card_id, []).append({"series_id": sid, "name": name, "reviews": reviews})
    # 原卡不在了的标记：来源车型用研究的车型兜底（没有口碑数）
    orphan_series = sorted({s for r in rows if r[1] is None for s in r[4]})
    names: dict[int, str] = {}
    if orphan_series:
        cur = await conn.execute("SELECT id, name FROM series WHERE id = ANY(%s)", (orphan_series,))
        names = dict(await cur.fetchall())

    out = []
    for (mark_id, card_id, study_id, short_id, series_ids, snap_no, snap_title, snap_scene, snap_theme, name, code,
         marked_at, exported_at, change, change_from, busy, card_no, main_scene, relation, review_count,
         owner_count, title, theme, polarity, direction, value_theme, point) in rows:
        live = card_id is not None
        out.append({
            "id": mark_id, "card_id": card_id, "no": card_no if live else snap_no,
            "study": {"id": study_id, "short_id": short_id},
            "state": mark_state(card_id, change, busy), "change": change if live else None,
            "change_from": change_from if live else None,
            "title": title if live else snap_title, "polarity": polarity, "direction": direction,
            "scene": group_scene(main_scene if live else snap_scene), "theme": theme if live else snap_theme,
            "need": value_theme, "point": point,
            "vehicles": vehicles.get(card_id, []) if live else [
                {"series_id": s, "name": names.get(s, str(s)), "reviews": None} for s in series_ids
            ],
            "review_count": review_count, "owner_count": owner_count, "relation": relation,
            "marker": {"name": name, "code": code, "label": marker_label(name, code)},
            "marked_at": marked_at, "exported_at": exported_at,
        })
    return out


def _passes(row: dict[str, Any], f: MarkFilter, now: datetime) -> dict[str, bool]:
    """这一行在每个筛选维度上过不过。"""
    marked = row["marked_at"].astimezone(BEIJING)
    time_ok = True
    if f.since or f.until:
        time_ok = (not f.since or marked.date() >= f.since) and (not f.until or marked.date() <= f.until)
    elif f.t:
        time_ok = _in_window(marked, f.t, now)
    state = row["state"]
    return {
        "veh": f.veh is None or any(v["series_id"] == f.veh for v in row["vehicles"]),
        "study": f.study is None or row["study"]["id"] == f.study,
        "scene": not f.scene or row["scene"] == f.scene,
        "rel": not f.rel or row["relation"] == f.rel,
        "time": time_ok,
        "by": not f.by or _marker_key(row["marker"]["name"], row["marker"]["code"]) == f.by,
        "state": not f.state or state == f.state or (f.state == "attention" and state in ("changed", "gone")),
        "new": not f.new or row["exported_at"] is None,
    }


def _in_window(marked: datetime, window: str, now: datetime) -> bool:
    if window == "today":
        return marked.date() == now.date()
    return marked >= now - timedelta(days=int(window))


def _facets(rows: list[dict[str, Any]], passes: list[dict[str, bool]], now: datetime) -> dict[str, Any]:
    """每个筛选项后面的数量：按「其他筛选条件不变、只换这一项」算。"""
    def others(dim: str) -> list[dict[str, Any]]:
        return [r for r, p in zip(rows, passes) if all(ok for d, ok in p.items() if d != dim)]

    veh: Counter[tuple[int, str]] = Counter()
    for r in others("veh"):
        for v in r["vehicles"]:
            veh[(v["series_id"], v["name"])] += 1
    study = Counter((r["study"]["id"], r["study"]["short_id"]) for r in others("study"))
    scene = Counter(r["scene"] for r in others("scene"))
    order = scene_order(list(feishu_tags()["main_scenes"]))
    rel = Counter(r["relation"] for r in others("rel") if r["relation"])
    by = Counter((_marker_key(r["marker"]["name"], r["marker"]["code"]), r["marker"]["label"]) for r in others("by"))
    state = Counter(r["state"] for r in others("state"))
    timed = [r["marked_at"].astimezone(BEIJING) for r in others("time")]
    return {
        "veh": [{"value": sid, "label": name, "count": n} for (sid, name), n in veh.most_common()],
        "study": [{"value": sid, "label": short, "count": n} for (sid, short), n in sorted(study.items())],
        "scene": [
            {"value": s, "label": s, "count": scene[s]}
            for s in sorted(scene, key=lambda s: (order.index(s) if s in order else len(order), s))
        ],
        "rel": [{"value": r, "label": r, "count": rel[r]} for r in RELATIONS if rel[r]],
        "time": [
            {"value": key, "label": label, "count": sum(1 for m in timed if _in_window(m, key, now))}
            for key, label in TIME_LABELS.items()
        ],
        "by": [{"value": key, "label": label, "count": n} for (key, label), n in by.most_common()],
        "state": [{"value": s, "label": label, "count": state[s]} for s, label in STATE_LABELS.items() if state[s]],
        "new": sum(1 for r in others("new") if r["exported_at"] is None),
    }


def _sorted(rows: list[dict[str, Any]], f: MarkFilter) -> list[dict[str, Any]]:
    order = scene_order(list(feishu_tags()["main_scenes"]))
    keys = {
        "marked": lambda r: r["marked_at"],
        "reviews": lambda r: r["review_count"] if r["review_count"] is not None else -1,
        "study": lambda r: (r["study"]["id"], r["no"]),
        "scene": lambda r: (order.index(r["scene"]) if r["scene"] in order else len(order), r["scene"]),
        "vehicle": lambda r: r["vehicles"][0]["name"] if r["vehicles"] else "",
    }
    reverse = (f.dir == "desc") if f.dir else SORTS[f.sort][1]
    # 先按「标记时间新的在前、id」排好，再按所选的列稳定排序：同一个值里面顺序固定，分批取不会重不会漏
    base = sorted(rows, key=lambda r: r["id"])
    base.sort(key=lambda r: r["marked_at"], reverse=True)
    return sorted(base, key=keys[f.sort], reverse=reverse)


async def filtered_marks(conn, f: MarkFilter) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    """按筛选和排序给出标记（页面和导出共用），以及各筛选项的数量、全部标记。"""
    rows = await _load_rows(conn)
    now = datetime.now(BEIJING)
    passes = [_passes(r, f, now) for r in rows]
    kept = [r for r, p in zip(rows, passes) if all(p.values())]
    return _sorted(kept, f), _facets(rows, passes, now), rows


def _filter_query(
    veh: int | None = None, study: int | None = None, scene: str | None = None, rel: str | None = None,
    t: str | None = Query(None, pattern="^(today|7|30)$"), since: date | None = None, until: date | None = None,
    by: str | None = None, state: str | None = Query(None, pattern="^(ok|changed|gone|pending|attention)$"),
    new: bool = False, sort: str = Query("marked", pattern="^(marked|reviews|study|scene|vehicle)$"),
    dir: str | None = Query(None, pattern="^(asc|desc)$"),
) -> MarkFilter:
    return MarkFilter(veh=veh, study=study, scene=scene, rel=rel, t=t, since=since, until=until, by=by,
                      state=state, new=new, sort=sort, dir=dir)


@router.get("")
async def list_marks(
    veh: int | None = None, study: int | None = None, scene: str | None = None, rel: str | None = None,
    t: str | None = Query(None, pattern="^(today|7|30)$"), since: date | None = None, until: date | None = None,
    by: str | None = None, state: str | None = Query(None, pattern="^(ok|changed|gone|pending|attention)$"),
    new: bool = False, sort: str = Query("marked", pattern="^(marked|reviews|study|scene|vehicle)$"),
    dir: str | None = Query(None, pattern="^(asc|desc)$"), cursor: int = Query(0, ge=0),
) -> dict:
    f = _filter_query(veh, study, scene, rel, t, since, until, by, state, new, sort, dir)
    async with await aconnect() as conn:
        rows, facets, everything = await filtered_marks(conn, f)
        page = rows[cursor:cursor + PAGE_SIZE]
        # 只给这一批补大字段：故事第一段、场景卡包含的要点
        ids = [r["card_id"] for r in page if r["card_id"] is not None]
        heavy: dict[int, tuple] = {}
        if ids:
            cur = await conn.execute(
                "SELECT id, story, scene_note, kind, need, solutions FROM cards WHERE id = ANY(%s)", (ids,),
            )
            heavy = {r[0]: r[1:] for r in await cur.fetchall()}
    items = []
    for r in page:
        story, note, kind, need, solutions = heavy.get(r["card_id"], (None, None, None, None, None))
        if kind == "idea":
            # 座舱 idea（v4.15）：表格里那一栏写用户需求，小字写第一个解法
            first = next((s.get("text") for s in solutions or [] if s.get("text")), "")
            items.append({**r, "kind": "idea", "story_preview": need or "", "point": first})
            continue
        items.append({
            **r, "kind": "card", "story_preview": _first_paragraph(story),
            "point": point_text({"point": r["point"], "scene_note": note}),
        })
    end = cursor + len(page)
    exportable = sum(1 for r in rows if r["card_id"] is not None)
    return {
        "total": len(rows), "all": len(everything), "items": items,
        "next_cursor": end if end < len(rows) else None, "facets": facets,
        "attention": sum(1 for r in everything if r["state"] in ("changed", "gone")),
        "exportable": exportable, "skipped": len(rows) - exportable,
        "limit": MARK_LIMIT, "sort": f.sort, "desc": (f.dir == "desc") if f.dir else SORTS[f.sort][1],
    }


# ── 入库候选导出（PLAN §7.7、§11 v4.12） ──────────────────────────────────────

class ExportIn(BaseModel):
    filters: MarkFilter = Field(default_factory=MarkFilter)
    mark_ids: list[int] | None = Field(default=None, max_length=20000)  # 勾选了几行就只导这几行
    nickname: bool = False


def filter_text(f: MarkFilter, facets: dict[str, Any]) -> str:
    """「导出说明」里的筛选条件，用页面上的叫法。"""
    def label(dim: str, value: Any) -> str:
        return next((str(o["label"]) for o in facets[dim] if o["value"] == value), str(value))

    parts = []
    if f.veh is not None:
        parts.append(f"来源车型：{label('veh', f.veh)}")
    if f.study is not None:
        parts.append(f"研究：{label('study', f.study)}")
    if f.scene:
        parts.append(f"用车场景：{f.scene}")
    if f.rel:
        parts.append(f"与场景库：{f.rel}")
    if f.since or f.until:
        parts.append(f"标记时间：{f.since or '最早'} 至 {f.until or '今天'}")
    elif f.t:
        parts.append(f"标记时间：{TIME_LABELS[f.t]}")
    if f.by:
        parts.append(f"标记人：{label('by', f.by)}")
    if f.state:
        parts.append("状态：" + ("需要看一下的（重算后有变化、原卡不在了）" if f.state == "attention"
                                else STATE_LABELS[f.state]))
    if f.new:
        parts.append("只看还没导出过的")
    return "；".join(parts) or "无（全部入库候选）"


@router.post("/export")
async def export_marks(body: ExportIn) -> Response:
    f = body.filters
    async with await aconnect() as conn:
        rows, facets, _ = await filtered_marks(conn, f)
        if body.mark_ids is not None:
            wanted = set(body.mark_ids)
            rows = [r for r in rows if r["id"] in wanted]
        by_id = {
            c["id"]: c for c in await load_cards(conn, None, [r["card_id"] for r in rows if r["card_id"] is not None])
        }
        cards = []
        skipped = []
        for r in rows:
            card = by_id.get(r["card_id"])
            if not card:
                skipped.append(r)
                continue
            card["mark"] = {
                "marked_at": r["marked_at"], "marker": r["marker"]["label"], "exported_at": r["exported_at"],
            }
            cards.append(card)
        if not cards:
            raise HTTPException(400, "没有可导出的场景卡（原卡不在了的标记没有内容可导）")

        new_cards, evidence_cards = split_cards(cards)
        headers = main_headers(body.nickname, marks=True)
        main_rows = [card_row(c, body.nickname, marks=True) for c in new_cards]
        append = [r for c in evidence_cards for r in append_rows(c, body.nickname)]
        missing = [
            f"{c['no']} 缺：{'、'.join(lack)}"
            for c, row in zip(new_cards, main_rows) if (lack := missing_required(headers, row))
        ]
        now = datetime.now(BEIJING)
        scope = filter_text(f, facets)
        if body.mark_ids is not None:
            scope += f"（只导出勾选的 {len(rows)} 行）"
        name, desc = SORTS[f.sort]
        reverse = (f.dir == "desc") if f.dir else desc
        notes = [
            ["导出时间", time_text(now) + "（北京时间）"],
            ["筛选条件", scope],
            ["排序", f"{name}（{'从大到小 / 从新到旧' if reverse else '从小到大 / 从旧到新'}），和页面一致"],
            ["新增候选", f"{len(new_cards)} 张（与场景库关系是「新卡」「有相关」的卡，一行一张）"],
            ["追加证据清单", f"{len(evidence_cards)} 张补证据卡，{len(append)} 行（一行对应场景库里的一张已有卡）"],
            ["没导出的标记", "无" if not skipped else f"{len(skipped)} 张：\n" + "\n".join(
                f"{r['no']} {r['title']}（{STATE_LABELS['pending' if r['state'] == 'pending' else 'gone']}）"
                for r in skipped
            )],
            ["必填列缺失（新增候选）", "无" if not missing else f"{len(missing)} 张：\n" + "\n".join(missing)],
            ["车主昵称", "包含（场景库网页是公开的，贴入前请确认）" if body.nickname else "不包含"],
            ["典型原声", "车主原话逐字摘录，未做改写；每张卡 2 条支持的 + 1 条反向的，没有反向声音的留空"],
            ["编号", "「编号」列是本平台的卡片编号（如 R2S-6-03），不是场景库的正式编号"],
        ]
        data = to_xlsx([
            ("新增候选", headers, main_rows),
            ("追加证据清单", append_headers(body.nickname), append),
            ("导出说明", ["项目", "内容"], notes),
        ])
        await conn.execute(
            "UPDATE card_marks SET exported_at=now() WHERE id = ANY(%s)",
            ([r["id"] for r in rows if r["card_id"] in by_id],),
        )
    return _attachment(data, f"入库候选_{now:%Y-%m-%d}_{len(cards)}张.xlsx", XLSX_TYPE)
