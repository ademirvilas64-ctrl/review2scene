"""卡片标记（入库候选，PLAN §7.9 v4.12）。

标记不挂在卡片编号上：研究重新写卡时旧卡全部删掉、重新排号，编号会变。每张卡有一个不随重算变化的身份键
（cards.ident），标记按「研究 + 身份键」存；写卡事务里插完新卡后调用 relink_marks 把标记重新对到新卡上。

- 场景卡：主题 + 用车场景 + 方向；通用卡：主题 + 要点 + 方向；
- v4.10 前的卡（按要点拆场景版本）：主题 + 要点 + 方向 + 场景三项。
"""

from __future__ import annotations

from typing import Any

from app.taxonomy import GENERAL_MAIN_SCENE

MARK_LIMIT = 100  # 每个研究最多标多少张

# 研究是不是正在重算：旧卡已删、新卡还没写出来的这段时间，标记显示「研究重算中」，不算「原卡不在了」
BUSY_SQL = (
    "(st.status IN ('pending', 'running') OR EXISTS ("
    "SELECT 1 FROM tasks t WHERE t.study_id = st.id AND t.status NOT IN ('done', 'failed')))"
)


def card_kind(main_scene: str | None, point: str | None, note: dict[str, Any] | None) -> str:
    """卡的种类：scene 场景卡（主题 × 场景，v4.11）| general 通用卡 | legacy v4.10 前按要点拆场景版本的卡。"""
    if (note or {}).get("points"):
        return "scene"
    return "general" if main_scene == GENERAL_MAIN_SCENE and point else "legacy"


def card_ident(
    theme: str, direction: str | None, main_scene: str | None, point: str | None, note: dict[str, Any] | None,
    aspect: str | None = None, sub_scene: str | None = None, stage: str | None = None,
) -> str:
    kind = card_kind(main_scene, point, note)
    if kind == "scene":
        return f"s|{theme}|{main_scene or ''}|{direction or ''}"
    if kind == "general":
        return f"g|{theme}|{point}|{direction or ''}"
    return f"l|{theme}|{point or aspect or ''}|{direction or ''}|{main_scene or ''}|{sub_scene or ''}|{stage or ''}"


def unique_ident(ident: str, seen: dict[str, int]) -> str:
    """同一研究里身份键撞了的（正常不会），按出现顺序加 #2、#3。"""
    seen[ident] = seen.get(ident, 0) + 1
    return ident if seen[ident] == 1 else f"{ident}#{seen[ident]}"


def relinked_change(snap_no: str, change: str | None, change_from: str | None, new_no: str) -> tuple[str, str | None]:
    """标记重新对上卡之后要提示什么：编号变了写 renumbered（记用户上次确认时看到的编号），没变写 rewritten。"""
    origin = change_from if change == "renumbered" and change_from else snap_no
    if origin != new_no:
        return "renumbered", origin
    return "rewritten", None


def mark_state(card_id: int | None, change: str | None, busy: bool) -> str:
    """ok 正常 | changed 重算后有变化 | gone 原卡不在了 | pending 研究重算中。"""
    if card_id is None:
        return "pending" if busy else "gone"
    return "changed" if change else "ok"


async def relink_marks(conn, study_id: int) -> int:
    """写卡事务里、插完新卡后调用：把这个研究的标记按身份键对到新卡上，返回对上的条数。
    没对上的保持 card_id 为空（旧卡删除时已自动置空），由人决定取消还是重新标。"""
    cur = await conn.execute(
        "SELECT id, ident, snap_no, change, change_from, removed_at FROM card_marks WHERE study_id=%s",
        (study_id,),
    )
    marks = await cur.fetchall()
    if not marks:
        return 0
    cur = await conn.execute(
        "SELECT ident, id, card_no, title, main_scene, theme FROM cards WHERE study_id=%s AND ident = ANY(%s)",
        (study_id, [m[1] for m in marks]),
    )
    cards = {r[0]: r[1:] for r in await cur.fetchall()}
    linked = 0
    for mark_id, ident, snap_no, change, change_from, removed_at in marks:
        card = cards.get(ident)
        if not card:
            continue
        card_id, card_no, title, main_scene, theme = card
        # 已取消（等着撤销）的标记只跟上卡，不记提示
        new_change, new_from = (None, None) if removed_at else relinked_change(snap_no, change, change_from, card_no)
        await conn.execute(
            "UPDATE card_marks SET card_id=%s, snap_no=%s, snap_title=%s, snap_scene=%s, snap_theme=%s, "
            "change=%s, change_from=%s WHERE id=%s",
            (card_id, card_no, title or "", main_scene, theme, new_change, new_from, mark_id),
        )
        linked += 1
    return linked


def assign_idents(rows: list[tuple]) -> dict[int, str]:
    """rows：(id, theme, direction, main_scene, point, scene_note, aspect, sub_scene, stage)，按 short_no 排好。"""
    seen: dict[str, int] = {}
    return {r[0]: unique_ident(card_ident(*r[1:]), seen) for r in rows}


IDENT_ROWS_SQL = (
    "SELECT id, theme, direction, main_scene, point, scene_note, aspect, sub_scene, stage "
    "FROM cards WHERE study_id=%s ORDER BY short_no"
)


async def ensure_idents(conn, study_ids: list[int]) -> None:
    """新旧版本交替发布时，旧版本 worker 写出的卡没有身份键：用到时现补，并把标记重新对上。"""
    cur = await conn.execute(
        "SELECT DISTINCT study_id FROM cards WHERE study_id = ANY(%s) AND ident IS NULL", (study_ids,),
    )
    for (study_id,) in await cur.fetchall():
        async with conn.transaction():
            cur = await conn.execute(IDENT_ROWS_SQL, (study_id,))
            for card_id, ident in assign_idents(await cur.fetchall()).items():
                await conn.execute("UPDATE cards SET ident=%s WHERE id=%s", (ident, card_id))
            await relink_marks(conn, study_id)


MARK_LOCK = 8412  # 标记上限用的咨询锁的命名空间（和别处的锁不撞就行）


async def lock_and_count(conn, study_ids: list[int]) -> dict[int, int]:
    """事务里调用：按 id 顺序给每个研究上一把咨询锁（两个人抢最后一个名额时排队，顺序固定不会互相卡死），
    返回各研究现有的标记数。原卡不在了的标记也占名额，取消后才腾出来。

    不锁 studies 行：写卡事务会改那一行，标记这边再等它删卡，两边会互相卡死。"""
    for study_id in sorted(study_ids):
        await conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (MARK_LOCK, study_id))
    cur = await conn.execute(
        "SELECT study_id, count(*) FROM card_marks WHERE study_id = ANY(%s) AND removed_at IS NULL GROUP BY 1",
        (study_ids,),
    )
    counts = {s: 0 for s in study_ids}
    counts.update({s: n for s, n in await cur.fetchall()})
    return counts


def marker_label(name: str | None, code: str | None) -> str:
    """标记人的显示：填了称呼的用称呼，没填的用浏览器代号前 4 位。"""
    if name:
        return name
    return f"未署名（浏览器 {(code or '')[:4].upper()}）" if code else "未署名"
