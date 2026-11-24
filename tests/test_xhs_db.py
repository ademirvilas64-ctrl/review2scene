"""小红书采集流程（要 Postgres，同 test_pipeline_db.py 的 TEST_DATABASE_URL）：用假组件跑
搜索 → 分配 → 取详情 → 规则筛 → 模型筛 → 排抽取；被拦即停；账号状态、额度、连续超时（PLAN §5.2 v4.13）。"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import date

import httpx
import psycopg
import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not TEST_URL or "test" not in TEST_URL.rsplit("/", 1)[-1], reason="需要 TEST_DATABASE_URL（库名含 test）",
)

LONG = "带娃自驾去了趟海边，后排空间够用，冰箱一路冰着酸奶和水果，孩子说比爸爸以前的车舒服多了😂"


def search_hit(note_id: str, title: str, note_type: str = "normal") -> dict:
    return {"note_id": note_id, "xsec_token": f"tok-{note_id}", "type": note_type, "title": title,
            "author_id": f"u-{note_id}", "author_name": f"作者{note_id}", "stats": {}, "rank": 0}


# 搜索词 → 结果（名次按顺序）
RESULTS = {
    "蔚来ES8": ["n1", "n2", "v1", "n3"],
    "蔚来ES8 家庭长途": ["n2", "n4", "n5"],
}
TITLES = {"n1": "ES8 带娃自驾 🚗", "n2": "ES8 提车作业", "n3": "到店优惠", "n4": "短笔记", "n5": "看不了", "v1": "视频"}
DETAILS = {
    "n1": {"content": LONG, "post": date(2025, 8, 1)},
    "n2": {"content": "提车作业：选配清单如下，外观白内饰橙，选了 6 座版，交付中心小哥很专业。", "post": date(2025, 7, 1)},
    "n3": {"content": "ES8 到店直降两万，订车找我，私信留电话，名额有限先到先得，带你看车试驾。", "post": date(2025, 6, 1)},
    "n4": {"content": "好开！", "post": date(2025, 6, 1)},
}
VERDICT_BY_ID = {"n1": ("车主真实体验", "讲了带娃出游的实际体验"), "n2": ("只晒提车、没有体验", "只有选配和提车"),
                 "n3": ("销售 / 门店号", "到店优惠、引导私信")}


@pytest.fixture
def db(monkeypatch):
    from app.config import get_settings
    from app.llm.config import invalidate

    monkeypatch.setenv("DATABASE_URL", TEST_URL)
    get_settings.cache_clear()
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    from app.migrations import run as migrate
    migrate()
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO series (id, autohome_id, name, brand) VALUES (1, 1, 'ES8', '蔚来')")
        study_id = conn.execute(
            "INSERT INTO studies (short_id, series_ids, sources, status, review_years, review_since, xhs_search_names) "
            "VALUES ('R2S-1', '{1}', '{autohome,xiaohongshu}', 'running', 3, '2023-11-12', '{\"1\": \"蔚来ES8\"}') "
            "RETURNING id"
        ).fetchone()[0]
        for seq, (word, query) in enumerate([(None, "蔚来ES8"), ("家庭长途", "蔚来ES8 家庭长途")]):
            qid = conn.execute(
                "INSERT INTO xhs_queries (study_id, series_id, seq, word, query) VALUES (%s,1,%s,%s,%s) RETURNING id",
                (study_id, seq, word, query),
            ).fetchone()[0]
            conn.execute("INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,1,'xhs_search',%s)",
                         (study_id, json.dumps({"query_id": qid})))
        conn.execute("UPDATE xhs_account SET state='ok'")
        conn.execute("UPDATE run_params SET value='0' WHERE key='xhs_interval_seconds'")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS m0_heartbeat (worker text PRIMARY KEY, started_at timestamptz NOT NULL, "
            "beat_at timestamptz NOT NULL, beats bigint NOT NULL DEFAULT 1)"
        )
    invalidate()
    yield study_id
    invalidate()
    get_settings.cache_clear()


def run(coro):
    return asyncio.run(coro)


def q(sql: str, params=()):
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        return conn.execute(sql, params).fetchall()


def fake_component(monkeypatch, *, search=None, detail=None, judge=None):
    from app.sources import xiaohongshu as xhs
    from app.stages import xhs_collect

    async def fake_search(query):
        return [{**search_hit(n, TITLES[n], "video" if n.startswith("v") else "normal"), "rank": i + 1}
                for i, n in enumerate(RESULTS[query])]

    async def fake_detail(note_id, token):
        assert token == f"tok-{note_id}"
        if note_id == "n5":
            raise xhs.XhsUnavailable("笔记看不了：当前笔记暂时无法浏览")
        d = DETAILS[note_id]
        return {"note_id": note_id, "type": "normal", "title": TITLES[note_id], "content": d["content"],
                "post_date": d["post"], "author_id": f"u-{note_id}", "author_name": f"作者{note_id}",
                "ip_location": None, "stats": {"likes": "10"}, "raw": {"note": {"noteId": note_id}}}

    async def fake_judge(settings, *, vehicle, title, content, author, semaphore=None):
        assert vehicle == "蔚来ES8"
        return VERDICT_BY_ID[next(k for k, t in TITLES.items() if t == title)]

    monkeypatch.setattr(xhs, "search", search or fake_search)
    monkeypatch.setattr(xhs, "fetch_detail", detail or fake_detail)
    monkeypatch.setattr(xhs_collect, "judge_note", judge or fake_judge)


async def _drain(types: tuple[str, ...]) -> int:
    """按队列顺序把这些类型的任务跑完（走 worker 的 _run_task），返回跑了几个。"""
    from app.db import aconnect
    from app.worker import loop

    n = 0
    while True:
        async with await aconnect() as conn:
            task = await loop._claim_task(conn, types)
        if task is None:
            return n
        await loop._run_task(task)
        n += 1


def test_collect_screen_and_scope(db, monkeypatch):
    from app.api.xhs import study_xhs_progress
    from app.db import aconnect
    from app.scope import load_scope

    fake_component(monkeypatch)
    assert run(_drain(("xhs_search", "xhs_detail"))) == 2 + 5  # 2 个词；5 篇取详情（v1 是视频，没取）
    assert run(_drain(("xhs_screen",))) == 3                   # n1 n2 n3 过了规则筛

    notes = {r[0]: r[1:] for r in q(
        "SELECT note_id, status, verdict, reason, hits FROM xhs_study_notes WHERE study_id=%s", (db,))}
    assert notes["n1"][0] == "kept" and notes["n1"][1] == "车主真实体验"
    assert notes["n2"][0] == "model_out" and notes["n2"][1] == "只晒提车、没有体验"
    assert notes["n2"][3] == {"蔚来ES8": 2, "蔚来ES8 家庭长途": 1}          # 两个词都搜到，只记一篇
    assert notes["n3"][0] == "model_out" and notes["n3"][1] == "销售 / 门店号"
    assert notes["n4"][0] == "rule_out" and "不到 30 字" in notes["n4"][2]
    assert notes["n5"][0] == "failed" and "暂时无法浏览" in notes["n5"][2]
    assert notes["v1"][0] == "rule_out" and "视频" in notes["v1"][2]

    # 存成口碑：标题、正文两段，原文一字不改；保留的排了抽取
    (rid, author, username, title, verdict) = q(
        "SELECT id, author_id, username, title, screen_verdict FROM reviews WHERE platform='xiaohongshu' AND show_id='n1'")[0]
    assert (author, username, title, verdict) == ("u-n1", "作者n1", "ES8 带娃自驾 🚗", "车主真实体验")
    assert q("SELECT seq, name, body FROM review_sections WHERE review_id=%s ORDER BY seq", (rid,)) == [
        (0, "标题", "ES8 带娃自驾 🚗"), (1, "正文", LONG)]
    assert q("SELECT payload->>'review_id' FROM tasks WHERE study_id=%s AND task_type='extract'", (db,)) == [(str(rid),)]

    async def scoped():
        async with await aconnect() as conn:
            scope = await load_scope(conn, db)
            where, params = scope.sql()
            cur = await conn.execute(f"SELECT r.show_id FROM reviews r WHERE {where} ORDER BY r.show_id", params)
            return [r[0] for r in await cur.fetchall()], await study_xhs_progress(conn, db)

    in_scope, progress = run(scoped())
    assert in_scope == ["n1"]  # 小红书只算本研究保留的
    assert progress["searched"] == 2 and progress["candidates"] == 6 and progress["kept"] == 1
    assert progress["screened_out"] == 4 and progress["not_fetched"] == 1 and progress["stopped"] is None
    by_query = {x["query"]: (x["found"], x["kept"]) for x in progress["queries"]}
    assert by_query == {"蔚来ES8": (4, 1), "蔚来ES8 家庭长途": (3, 0)}
    assert q("SELECT details, searches FROM xhs_account") == [(0, 0)]  # 假组件不走计数


def test_library_notes_are_not_fetched_again(db, monkeypatch):
    """笔记库累积：别的研究已取过详情、判过的笔记，不重抓、不重判。"""
    fake_component(monkeypatch)
    run(_drain(("xhs_search", "xhs_detail")))
    run(_drain(("xhs_screen",)))
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        study2 = conn.execute(
            "INSERT INTO studies (short_id, series_ids, sources, status) VALUES ('R2S-2', '{1}', '{autohome,xiaohongshu}', "
            "'running') RETURNING id").fetchone()[0]
        qid = conn.execute("INSERT INTO xhs_queries (study_id, series_id, seq, query) VALUES (%s,1,0,'蔚来ES8') RETURNING id",
                           (study2,)).fetchone()[0]
        conn.execute("INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,1,'xhs_search',%s)",
                     (study2, json.dumps({"query_id": qid})))

    async def no_detail(note_id, token):
        raise AssertionError("已有详情的笔记不该再取")

    async def no_judge(*args, **kwargs):
        raise AssertionError("已判过的笔记不该再判")

    fake_component(monkeypatch, detail=no_detail, judge=no_judge)
    run(_drain(("xhs_search", "xhs_detail", "xhs_screen")))
    statuses = dict(q("SELECT note_id, status FROM xhs_study_notes WHERE study_id=%s", (study2,)))
    assert statuses == {"n1": "kept", "n2": "model_out", "n3": "model_out", "v1": "rule_out"}


def test_blocked_stops_only_xiaohongshu(db, monkeypatch):
    from app.sources import xiaohongshu as xhs

    async def blocked(query):
        raise xhs.XhsBlocked("小红书要求安全验证或提示账号异常，已停止：安全验证")

    fake_component(monkeypatch, search=blocked)
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO tasks (study_id, series_id, task_type, payload) VALUES (%s,1,'fetch_list','{}')", (db,))
    assert run(_drain(("xhs_search", "xhs_detail"))) == 1  # 第一个就停，第二个词的任务一起结束
    assert q("SELECT status FROM xhs_queries WHERE study_id=%s", (db,)) == [("stopped",), ("stopped",)]
    assert q("SELECT task_type, status FROM tasks WHERE study_id=%s ORDER BY id", (db,)) == [
        ("xhs_search", "done"), ("xhs_search", "done"), ("fetch_list", "pending")]  # 汽车之家照常
    (notes, status) = q("SELECT stage_notes, status FROM studies WHERE id=%s", (db,))[0]
    assert "安全验证" in notes["xhs"]["stopped"] and status == "running"


def test_account_quota_streak_and_recovery(db, monkeypatch):
    """额度用完不再取；连续超时按被拦处理；被限制后管理员重新检查、组件说已登录才恢复。"""
    from app.sources import xiaohongshu as xhs

    calls: list[str] = []
    mode = {"detail": "timeout"}

    async def fake_request(method, path, body, timeout):
        calls.append(path)
        if path == xhs.STATUS_PATH:
            return {"is_logged_in": True, "username": "小号"}
        if mode["detail"] == "timeout":
            raise httpx.ReadTimeout("timeout")
        return {"data": {"note": {"noteId": body["feed_id"], "title": "t", "desc": "d", "time": 1754006400000}}}

    monkeypatch.setattr(xhs, "_request", fake_request)
    monkeypatch.setattr(xhs, "TIMEOUT_RETRIES", 0)

    # 连续 3 次超时：前两次只算这一篇失败，第三次按被拦停下
    for _ in range(2):
        with pytest.raises(xhs.XhsTimeout):
            run(xhs.fetch_detail("n1", "t"))
    with pytest.raises(xhs.XhsBlocked):
        run(xhs.fetch_detail("n1", "t"))
    assert q("SELECT state, fail_streak, details FROM xhs_account") == [("blocked", 3, 3)]
    with pytest.raises(xhs.XhsBlocked):
        run(xhs.fetch_detail("n1", "t"))  # 被限制后不再调组件
    assert len(calls) == 3

    snap = run(xhs.check_login())
    assert snap["state"] == "ok" and snap["username"] == "小号" and snap["reason"] is None
    assert q("SELECT fail_streak FROM xhs_account") == [(0,)]

    # 额度：今天已用到上限就不再取
    mode["detail"] = "ok"
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE run_params SET value='4' WHERE key='xhs_max_daily_details'")
    from app.llm.config import invalidate
    invalidate()
    note = run(xhs.fetch_detail("n9", "t"))
    assert note["note_id"] == "n9" and note["post_date"] == date(2025, 8, 1)
    with pytest.raises(xhs.XhsRateLimitExceeded):
        run(xhs.fetch_detail("n10", "t"))
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        assert conn.execute("SELECT details FROM xhs_account").fetchone() == (4,)
        # 换了一天（北京时间）计数归零
        conn.execute("UPDATE xhs_account SET usage_date = usage_date - 1")
    assert run(xhs.fetch_detail("n10", "t"))["note_id"] == "n10"
    assert q("SELECT details FROM xhs_account") == [(1,)]


def test_kept_notes_enter_card_pipeline_only_for_studies_that_chose_xhs(db, monkeypatch):
    """出卡取体验：小红书用自己的抽取版本（xhs-v1），只进勾了小红书、且保留了这篇的研究。"""
    from app.db import aconnect
    from app.scope import load_scope
    from app.stages.extract import XHS_PROMPT_VERSION
    from app.stages.theme_cell import _rebuild_experiences

    fake_component(monkeypatch)
    run(_drain(("xhs_search", "xhs_detail")))
    run(_drain(("xhs_screen",)))
    quote = "后排空间够用"
    start = LONG.index(quote)
    result = [{"polarity": "好评", "touchpoint": "后排空间", "share_signal": "无", "context": {},
               "nodes": [{"role": "体验", "text": "后排够用", "quote": quote, "section": 1,
                          "start": start, "end": start + len(quote)}]}]
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        for show_id in ("n1", "n2"):  # n2 被筛掉了，就算有抽取结果也不进
            rid = conn.execute("SELECT id FROM reviews WHERE show_id=%s", (show_id,)).fetchone()[0]
            conn.execute(
                "INSERT INTO extractions (review_id, prompt_version, cache_key, result) VALUES (%s,%s,%s,%s)",
                (rid, XHS_PROMPT_VERSION, f"k-{show_id}", json.dumps(result, ensure_ascii=False)),
            )
        autohome_only = conn.execute(
            "INSERT INTO studies (short_id, series_ids, status) VALUES ('R2S-3', '{1}', 'running') RETURNING id",
        ).fetchone()[0]

    async def rebuild(study_id):
        async with await aconnect() as conn:
            scope = await load_scope(conn, study_id)
            async with conn.transaction():
                return await _rebuild_experiences(conn, study_id, scope)

    assert run(rebuild(db)) == 1
    assert run(rebuild(autohome_only)) == 0
    assert q("SELECT r.show_id, n.quote FROM experiences e JOIN reviews r ON r.id = e.review_id "
             "JOIN experience_nodes n ON n.experience_id = e.id WHERE e.study_id=%s", (db,)) == [("n1", quote)]


def test_unreachable_component_is_not_counted_as_blocked(db, monkeypatch):
    """组件没启动（连接被拒）是平台自己的问题：报「连不上组件」，账号状态和连续失败次数都不动；研究的小红书停下。"""
    from app.sources import xiaohongshu as xhs

    async def refused(method, path, body, timeout):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(xhs, "_request", refused)
    monkeypatch.setattr(xhs, "TIMEOUT_RETRIES", 0)
    for _ in range(4):
        with pytest.raises(xhs.XhsUnreachable):
            run(xhs.search("蔚来ES8"))
    with pytest.raises(xhs.XhsUnreachable):
        run(xhs.login_qrcode())
    assert q("SELECT state, fail_streak, reason FROM xhs_account") == [("ok", 0, None)]

    # 设置页的操作超时（组件第一次启动浏览器慢）也不算被限制
    async def slow(method, path, body, timeout):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(xhs, "_request", slow)
    for _ in range(4):
        with pytest.raises(xhs.XhsTimeout):
            run(xhs.login_qrcode())
    assert q("SELECT state, fail_streak FROM xhs_account") == [("ok", 0)]
    monkeypatch.setattr(xhs, "_request", refused)

    fake_component(monkeypatch, search=xhs.search)  # 搜索走真的接口层，接口层连不上
    run(_drain(("xhs_search", "xhs_detail")))
    (notes,) = q("SELECT stage_notes FROM studies WHERE id=%s", (db,))[0]
    assert "连不上小红书组件" in notes["xhs"]["stopped"]
    assert q("SELECT DISTINCT status FROM xhs_queries WHERE study_id=%s", (db,)) == [("stopped",)]


def test_check_login_on_unbound_account(db, monkeypatch):
    """没绑定过的账号查登录状态：仍是未绑定，不写「登录已过期」；扫码登录后查到已登录才变成已登录。"""
    from app.sources import xiaohongshu as xhs

    logged_in = {"value": False}

    async def fake_request(method, path, body, timeout):
        assert path == xhs.STATUS_PATH
        return {"is_logged_in": logged_in["value"], "username": "小号" if logged_in["value"] else None}

    monkeypatch.setattr(xhs, "_request", fake_request)
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE xhs_account SET state='unbound'")
    snap = run(xhs.check_login())
    assert (snap["state"], snap["reason"]) == ("unbound", None)
    logged_in["value"] = True
    snap = run(xhs.check_login())
    assert (snap["state"], snap["username"]) == ("ok", "小号")
    logged_in["value"] = False  # 登录后又失效：这才是「已过期」
    snap = run(xhs.check_login())
    assert snap["state"] == "expired" and "过期" in snap["reason"]
