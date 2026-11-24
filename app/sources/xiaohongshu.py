"""小红书笔记采集（PLAN §5.2 v4.13）：通过平台内部的小红书组件（开源项目 xiaohongshu-mcp）读笔记。

- 只读：代码里只有 5 个调用（READ_ONLY_CALLS）：查登录状态、取登录二维码、解绑、搜索笔记、取笔记详情。
  发布、评论、点赞、收藏一概不调用，tests/test_xhs.py 检查这一点。
- 全员共用一个账号（xhs_account 那一行）。所有调用排一条队：worker 的各个实例和网站设置页都先拿同一把
  数据库咨询锁，两次操作之间至少隔 xhs_interval_seconds 秒。
- 每天的搜索次数、详情篇数按北京时间的日期记；详情到了 xhs_max_daily_details 就不再取。
- 被拦即停，不绕过：安全验证、要求重新登录、账号异常、连续几次超时都立刻停，原因写回 xhs_account，
  直到管理员在设置页重新检查登录状态或重新扫码。单次超时重试一次；拦截提示不重试。
- 连不上组件（没启动、地址不对）是平台自己的问题，不是被小红书限制：只停下、报出来，不改账号状态。
  设置页的操作（取二维码、查登录状态、解绑）超时不重试、不计入连续超时：组件第一次启动浏览器可能要一两分钟，
  重试只会让管理员多等一轮。
- 报错文字来自组件程序（v2.5.5），按文字分成：被拦、登录失效、这一篇看不了、其他。
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, AsyncIterator

import httpx
import psycopg

from app.config import get_settings
from app.db import aconnect
from app.llm.config import load as load_settings, param_int

logger = logging.getLogger(__name__)

STATUS_PATH = "/api/v1/login/status"
QRCODE_PATH = "/api/v1/login/qrcode"
LOGOUT_PATH = "/api/v1/login/cookies"
SEARCH_PATH = "/api/v1/feeds/search"
DETAIL_PATH = "/api/v1/feeds/detail"
# 只允许这 5 个调用；_request 遇到别的直接拒绝
READ_ONLY_CALLS = frozenset({
    ("GET", STATUS_PATH), ("GET", QRCODE_PATH), ("DELETE", LOGOUT_PATH),
    ("POST", SEARCH_PATH), ("POST", DETAIL_PATH),
})

SEARCH_FILTERS = {"sort_by": "综合", "note_type": "图文"}  # 综合排序、只要图文；只取首屏
NOTE_URL = "https://www.xiaohongshu.com/explore/{note_id}?xsec_token={token}&xsec_source=pc_search"

XHS_LOCK = 8413          # 咨询锁编号（marks.MARK_LOCK 是 8412）
WORKER_WAIT = 600        # worker 排队最多等多久（秒）
WEB_WAIT = 30            # 设置页排队最多等多久（秒）
TIMEOUT_RETRIES = 1      # 单次超时重试几次
FAIL_STREAK_LIMIT = 3    # 连续几次超时就按被拦处理
SEARCH_TIMEOUT = 90.0
DETAIL_TIMEOUT = 90.0
QRCODE_TIMEOUT = 150.0   # 组件第一次打开登录页较慢

BEIJING = timezone(timedelta(hours=8))
TODAY_SQL = "(now() AT TIME ZONE 'Asia/Shanghai')::date"

STATE_LABELS = {"unbound": "未绑定", "ok": "已登录", "expired": "已过期需重新扫码", "blocked": "被小红书限制"}

# 识别组件报错文字。先认被拦，再认登录失效，再认这一篇看不了
BLOCK_SIGNALS = ("安全验证", "captcha", "验证码", "账号异常", "账号存在异常", "访问频繁", "操作频繁")
LOGIN_SIGNALS = ("未登录", "登录态已失效", "重新扫码", "可能未登录")
UNAVAILABLE_SIGNALS = ("笔记不可访问", "笔记不存在", "仅作者可见", "暂时无法浏览", "因违规已被删除", "无法获取初始状态数据")


class XhsError(RuntimeError):
    """一次调用没成功（这个词、这一篇记为失败，接着做下一个）。"""


class XhsTimeout(XhsError):
    """组件超时（已重试过）。"""


class XhsUnavailable(XhsError):
    """这一篇笔记看不了：删除、仅作者可见等。不算被拦。"""


class XhsBusy(XhsError):
    """账号正被别的任务占用，排队超时；稍后再试。"""


class XhsStopped(XhsError):
    """小红书这一路要停下：下面几种。"""


class XhsBlocked(XhsStopped):
    """被小红书拦了（安全验证、账号异常、连续超时），不重试、不绕过。"""


class XhsNotLoggedIn(XhsStopped):
    """账号没绑定或登录已过期，要管理员重新扫码。"""


class XhsRateLimitExceeded(XhsStopped):
    """今天的详情额度用完了。"""


class XhsNotConfigured(XhsStopped):
    """小红书组件没部署或访问令牌不对。"""


class XhsUnreachable(XhsStopped):
    """连不上小红书组件（没启动或地址不对）。和账号无关，不改账号状态。"""


def configured() -> bool:
    return bool(get_settings().xhs_mcp_url)


def note_url(note_id: str, token: str | None) -> str:
    return NOTE_URL.format(note_id=note_id, token=token or "")


# ── 解析 ─────────────────────────────────────────────────────────────────────

def classify_error(text: str) -> XhsError:
    """按组件返回的报错文字归类。"""
    lowered = text.lower()
    if any(s in lowered for s in BLOCK_SIGNALS):
        return XhsBlocked(f"小红书要求安全验证或提示账号异常，已停止：{text[:200]}")
    if any(s in text for s in LOGIN_SIGNALS):
        return XhsNotLoggedIn(f"小红书登录已失效，请到设置页重新扫码：{text[:200]}")
    if any(s in text for s in UNAVAILABLE_SIGNALS):
        return XhsUnavailable(f"笔记看不了：{text[:200]}")
    return XhsError(f"小红书组件报错：{text[:300]}")


def _error_text(body: dict[str, Any]) -> str:
    parts = [str(body[k]) for k in ("error", "details", "message", "raw") if body.get(k)]
    return "；".join(parts)


def to_date(value: Any) -> date | None:
    """发布时间：秒或毫秒时间戳 → 北京时间的日期。"""
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    if ts > 1e11:
        ts /= 1000
    try:
        return datetime.fromtimestamp(ts, BEIJING).date()
    except (OverflowError, OSError, ValueError):
        return None


def _stats(interact: dict[str, Any]) -> dict[str, Any]:
    names = (("likes", "likedCount"), ("collects", "collectedCount"), ("comments", "commentCount"),
             ("shares", "sharedCount"))
    return {k: interact[src] for k, src in names if interact.get(src) not in (None, "")}


def _author(user: dict[str, Any]) -> tuple[str | None, str | None]:
    return (str(user["userId"]) if user.get("userId") else None), (user.get("nickname") or user.get("nickName") or None)


def parse_search(data: dict[str, Any]) -> list[dict[str, Any]]:
    """搜索结果 → [{note_id, xsec_token, type, title, author_id, author_name, stats, rank}]，名次从 1 起。
    视频也留着（由调用方记成「筛掉：视频」），混在结果里的话题、用户卡片不要。"""
    notes: list[dict[str, Any]] = []
    for feed in data.get("feeds") or []:
        if not isinstance(feed, dict) or not feed.get("id"):
            continue
        if feed.get("modelType") not in (None, "", "note"):
            continue
        card = feed.get("noteCard") or {}
        author_id, author_name = _author(card.get("user") or {})
        notes.append({
            "note_id": str(feed["id"]),
            "xsec_token": feed.get("xsecToken") or None,
            "type": card.get("type") or "",
            "title": card.get("displayTitle") or "",
            "author_id": author_id,
            "author_name": author_name,
            "stats": _stats(card.get("interactInfo") or {}),
            "rank": len(notes) + 1,
        })
    return notes


def parse_detail(data: dict[str, Any]) -> dict[str, Any]:
    """详情 → {note_id, type, title, content, post_date, author_id, author_name, ip_location, stats}。
    标题和正文原样保留（表情、话题标签都在）。返回体可能是 data.note，也可能是 data.data.note。"""
    inner = data.get("data") if isinstance(data.get("data"), dict) else data
    note = inner.get("note") or data.get("note") or {}
    author_id, author_name = _author(note.get("user") or {})
    return {
        "note_id": str(note.get("noteId") or data.get("feed_id") or ""),
        "type": note.get("type") or "",
        "title": note.get("title") or "",
        "content": note.get("desc") or "",
        "post_date": to_date(note.get("time")),
        "author_id": author_id,
        "author_name": author_name,
        "ip_location": note.get("ipLocation") or None,
        "stats": _stats(note.get("interactInfo") or {}),
    }


# ── 调用 ─────────────────────────────────────────────────────────────────────

async def _request(method: str, path: str, body: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
    if (method, path) not in READ_ONLY_CALLS:
        raise ValueError(f"不允许的小红书调用：{method} {path}")
    cfg = get_settings()
    if not cfg.xhs_mcp_url:
        raise XhsNotConfigured("小红书组件还没部署（缺 XHS_MCP_URL）")
    headers = {"Authorization": f"Bearer {cfg.xhs_mcp_token}"} if cfg.xhs_mcp_token else {}
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0)) as client:
        resp = await client.request(method, f"{cfg.xhs_mcp_url}{path}", headers=headers, json=body)
    try:
        payload = resp.json()
    except ValueError:
        payload = {"raw": resp.text[:300]}
    if not isinstance(payload, dict):
        payload = {"raw": str(payload)[:300]}
    if resp.status_code == 401:
        raise XhsNotConfigured("小红书组件拒绝了访问令牌（检查 XHS_MCP_TOKEN）")
    if resp.status_code != 200 or payload.get("success") is False:
        raise classify_error(_error_text(payload) or f"HTTP {resp.status_code}")
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


@dataclass
class _Turn:
    conn: psycopg.AsyncConnection
    params: dict[str, str]
    interval: int


@asynccontextmanager
async def _turn(wait: float) -> AsyncIterator[_Turn]:
    """排到账号的使用权（跨进程一条队），并且离上一次操作至少隔 xhs_interval_seconds 秒。"""
    settings = await load_settings()
    interval = max(0, param_int(settings.params, "xhs_interval_seconds", 3))
    async with await aconnect() as conn:
        deadline = time.monotonic() + wait
        while True:
            cur = await conn.execute("SELECT pg_try_advisory_lock(%s)", (XHS_LOCK,))
            if (await cur.fetchone())[0]:
                break
            if time.monotonic() > deadline:
                raise XhsBusy("小红书账号正在被别的任务使用，稍后再试")
            await asyncio.sleep(0.5)
        try:
            await conn.execute(
                f"UPDATE xhs_account SET usage_date={TODAY_SQL}, searches=0, details=0 "
                f"WHERE id=1 AND usage_date IS DISTINCT FROM {TODAY_SQL}"
            )
            cur = await conn.execute("SELECT extract(epoch FROM now() - last_op_at) FROM xhs_account WHERE id=1")
            row = await cur.fetchone()
            elapsed = row[0] if row else None
            if elapsed is not None and float(elapsed) < interval:
                await asyncio.sleep(interval - float(elapsed))
            yield _Turn(conn, settings.params, interval)
        finally:
            try:
                await conn.execute("UPDATE xhs_account SET last_op_at=now(), updated_at=now() WHERE id=1")
                await conn.execute("SELECT pg_advisory_unlock(%s)", (XHS_LOCK,))
            except psycopg.Error:
                logger.warning("释放小红书账号锁失败（连接关闭时会自动释放）", exc_info=True)


async def _set_state(conn: psycopg.AsyncConnection, state: str, reason: str | None) -> None:
    # 没绑定过的账号谈不上"过期"：状态还是未绑定，也不写过期的原因
    keep_unbound = "%s = 'expired' AND state = 'unbound'"
    await conn.execute(
        f"UPDATE xhs_account SET state = CASE WHEN {keep_unbound} THEN 'unbound' ELSE %s END, "
        f"reason = CASE WHEN {keep_unbound} THEN NULL ELSE %s END, checked_at=now(), updated_at=now() WHERE id=1",
        (state, state, state, reason[:500] if reason else None),
    )


async def _call(turn: _Turn, method: str, path: str, body: dict[str, Any] | None, timeout: float,
                *, count_streak: bool = True) -> dict[str, Any]:
    """调一次组件：超时重试一次；连续几次超时按被拦处理（count_streak，只算搜索和取详情，设置页的操作不重试）；
    被拦、登录失效写回账号状态。"""
    retries = TIMEOUT_RETRIES if count_streak else 0
    for attempt in range(retries + 1):
        try:
            data = await _request(method, path, body, timeout)
        except httpx.TransportError as exc:
            unreachable = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
            what = f"连不上（{type(exc).__name__}）" if unreachable else "超时"
            if attempt < retries:
                logger.info("小红书组件%s，%d 秒后重试", what, turn.interval)
                await asyncio.sleep(turn.interval)
                continue
            if unreachable:
                raise XhsUnreachable("连不上小红书组件（组件没启动或地址不对），请管理员检查组件") from exc
            if not count_streak:
                raise XhsTimeout("小红书组件响应超时，请稍后再试") from exc
            cur = await turn.conn.execute(
                "UPDATE xhs_account SET fail_streak = fail_streak + 1, updated_at=now() WHERE id=1 RETURNING fail_streak",
            )
            row = await cur.fetchone()
            streak = row[0] if row else 1
            if streak >= FAIL_STREAK_LIMIT:
                reason = f"小红书组件连续 {streak} 次超时，可能被小红书限制了，已停止"
                await _set_state(turn.conn, "blocked", reason)
                raise XhsBlocked(reason) from exc
            raise XhsTimeout(f"小红书组件{what}") from exc
        except XhsBlocked as exc:
            await _set_state(turn.conn, "blocked", str(exc))
            raise
        except XhsNotLoggedIn as exc:
            await _set_state(turn.conn, "expired", str(exc))
            raise
        await turn.conn.execute("UPDATE xhs_account SET fail_streak=0 WHERE id=1 AND fail_streak <> 0")
        return data
    raise AssertionError("unreachable")


async def _require_ok(conn: psycopg.AsyncConnection) -> None:
    """账号不是「已登录」就不调组件，直接停。"""
    cur = await conn.execute("SELECT state, reason FROM xhs_account WHERE id=1")
    row = await cur.fetchone()
    state, reason = row if row else ("unbound", None)
    if state == "ok":
        return
    if state == "blocked":
        raise XhsBlocked(reason or "小红书账号被限制，请到设置页重新检查")
    if state == "expired":
        raise XhsNotLoggedIn(reason or "小红书登录已过期，请到设置页重新扫码")
    raise XhsNotLoggedIn("小红书账号还没有绑定，请到设置页扫码绑定")


# ── 采集（worker 用）──────────────────────────────────────────────────────────

async def search(query: str) -> list[dict[str, Any]]:
    """搜一个词的首屏结果。"""
    async with _turn(WORKER_WAIT) as turn:
        await _require_ok(turn.conn)
        await turn.conn.execute("UPDATE xhs_account SET searches = searches + 1 WHERE id=1")
        data = await _call(turn, "POST", SEARCH_PATH, {"keyword": query, "filters": SEARCH_FILTERS}, SEARCH_TIMEOUT)
    return parse_search(data)


async def fetch_detail(note_id: str, xsec_token: str | None) -> dict[str, Any]:
    """取一篇笔记的详情；返回 parse_detail 的结果，外加 raw（组件原始返回，含顺带的评论）。"""
    async with _turn(WORKER_WAIT) as turn:
        await _require_ok(turn.conn)
        cap = param_int(turn.params, "xhs_max_daily_details", 300)
        cur = await turn.conn.execute("SELECT details FROM xhs_account WHERE id=1")
        row = await cur.fetchone()
        if row and row[0] >= cap:
            raise XhsRateLimitExceeded(f"今天的小红书详情额度（{cap} 篇）用完了")
        await turn.conn.execute("UPDATE xhs_account SET details = details + 1 WHERE id=1")
        data = await _call(turn, "POST", DETAIL_PATH, {"feed_id": note_id, "xsec_token": xsec_token or ""},
                           DETAIL_TIMEOUT)
    note = parse_detail(data)
    note["note_id"] = note["note_id"] or note_id
    note["raw"] = data
    return note


# ── 账号（设置页用）──────────────────────────────────────────────────────────

async def account_snapshot(conn: psycopg.AsyncConnection) -> dict[str, Any]:
    """账号状态和今天的用量。不调组件。"""
    settings = await load_settings()
    cap = param_int(settings.params, "xhs_max_daily_details", 300)
    cur = await conn.execute(
        f"""
        SELECT state, reason, username, checked_at,
               CASE WHEN usage_date = {TODAY_SQL} THEN searches ELSE 0 END,
               CASE WHEN usage_date = {TODAY_SQL} THEN details ELSE 0 END
        FROM xhs_account WHERE id=1
        """
    )
    row = await cur.fetchone()
    state, reason, username, checked_at, searches, details = row or ("unbound", None, None, None, 0, 0)
    return {
        "configured": configured(),
        "state": state,
        "state_label": STATE_LABELS.get(state, state),
        "reason": reason,
        "username": username,
        "checked_at": checked_at.isoformat() if checked_at else None,
        "searches_today": searches,
        "details_today": details,
        "daily_cap": cap,
        "remaining": max(0, cap - details),
    }


async def check_login() -> dict[str, Any]:
    """问组件现在登没登录，同步到 xhs_account。被限制过的账号也靠这一步恢复（管理员确认处理过之后）。"""
    async with _turn(WEB_WAIT) as turn:
        data = await _call(turn, "GET", STATUS_PATH, None, 60.0, count_streak=False)
        if data.get("is_logged_in"):
            await turn.conn.execute(
                "UPDATE xhs_account SET state='ok', reason=NULL, fail_streak=0, username=coalesce(%s, username), "
                "checked_at=now(), updated_at=now() WHERE id=1",
                (data.get("username") or None,),
            )
        else:
            await _set_state(turn.conn, "expired", "小红书登录已过期，请重新扫码")
        return await account_snapshot(turn.conn)


async def login_qrcode() -> dict[str, Any]:
    """取登录二维码，由管理员本人用手机扫；平台不代登录。"""
    async with _turn(WEB_WAIT) as turn:
        data = await _call(turn, "GET", QRCODE_PATH, None, QRCODE_TIMEOUT, count_streak=False)
    img = data.get("img") or ""
    if img and not img.startswith("data:image/"):
        img = "data:image/png;base64," + img
    if len(img) > 2_000_000:
        raise XhsError("组件返回的二维码图片异常")
    return {"is_logged_in": bool(data.get("is_logged_in")), "timeout": data.get("timeout"), "img": img or None}


async def unbind() -> dict[str, Any]:
    """清掉组件里保存的登录态。"""
    async with _turn(WEB_WAIT) as turn:
        await _call(turn, "DELETE", LOGOUT_PATH, None, 30.0, count_streak=False)
        await turn.conn.execute(
            "UPDATE xhs_account SET state='unbound', reason=NULL, username=NULL, fail_streak=0, "
            "checked_at=now(), updated_at=now() WHERE id=1",
        )
        return await account_snapshot(turn.conn)
