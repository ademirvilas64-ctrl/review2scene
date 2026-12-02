"""任务队列（要 Postgres，同 test_pipeline_db.py 的 TEST_DATABASE_URL）：领任务、续跑、阶段推进。"""

from __future__ import annotations

import asyncio
import os

import psycopg
import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not TEST_URL or "test" not in TEST_URL.rsplit("/", 1)[-1], reason="需要 TEST_DATABASE_URL（库名含 test）",
)


@pytest.fixture
def db(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("DATABASE_URL", TEST_URL)
    get_settings.cache_clear()
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    from app.migrations import run as migrate
    migrate()
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO series (id, autohome_id, name) VALUES (1, 1, '测试车')")
        study_id = conn.execute(
            "INSERT INTO studies (short_id, series_ids, status) VALUES ('R2S-1', '{1}', 'running') RETURNING id"
        ).fetchone()[0]
        conn.execute(
            "CREATE TABLE IF NOT EXISTS m0_heartbeat (worker text PRIMARY KEY, started_at timestamptz NOT NULL, "
            "beat_at timestamptz NOT NULL, beats bigint NOT NULL DEFAULT 1)"
        )
    yield study_id
    get_settings.cache_clear()


def run(coro):
    return asyncio.run(coro)


async def _conn():
    return await psycopg.AsyncConnection.connect(TEST_URL, autocommit=True)


def test_claim_respects_types_and_is_exclusive(db):
    from app.worker import loop

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO tasks (study_id, series_id, task_type) VALUES (%s, 1, 'fetch_detail'), (%s, 1, 'extract')",
                     (db, db))

    async def go():
        async with await _conn() as a, await _conn() as b:
            first = await loop._claim_task(a, loop.MODEL_TYPES)
            second = await loop._claim_task(b, loop.MODEL_TYPES)
            fetch = await loop._claim_task(b, loop.FETCH_TYPES)
            return first, second, fetch

    first, second, fetch = run(go())
    assert first["task_type"] == "extract" and second is None and fetch["task_type"] == "fetch_detail"
    with psycopg.connect(TEST_URL) as conn:
        assert conn.execute("SELECT count(*) FROM tasks WHERE status='running' AND claimed_by=%s",
                            (loop.WORKER_ID,)).fetchone()[0] == 2


def test_orphaned_tasks_are_requeued(db):
    from app.worker import loop

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        # 旧进程领的任务：心跳里的启动时刻晚于任务开始时刻 → 进程重启过
        conn.execute("INSERT INTO m0_heartbeat (worker, started_at, beat_at) VALUES ('old-host', now(), now())")
        conn.execute("INSERT INTO tasks (study_id, task_type, status, started_at, claimed_by) "
                     "VALUES (%s, 'extract', 'running', now() - interval '5 minutes', 'old-host')", (db,))
        # 心跳停了的 worker
        conn.execute("INSERT INTO m0_heartbeat (worker, started_at, beat_at) "
                     "VALUES ('dead-host', now() - interval '1 hour', now() - interval '5 minutes')")
        conn.execute("INSERT INTO tasks (study_id, task_type, status, started_at, claimed_by) "
                     "VALUES (%s, 'extract', 'running', now() - interval '10 minutes', 'dead-host')", (db,))
        # 活着的 worker 正在跑的任务不能动
        conn.execute("INSERT INTO m0_heartbeat (worker, started_at, beat_at) "
                     "VALUES ('live-host', now() - interval '1 hour', now())")
        conn.execute("INSERT INTO tasks (study_id, task_type, status, started_at, claimed_by) "
                     "VALUES (%s, 'extract', 'running', now() - interval '1 minute', 'live-host')", (db,))

    async def go():
        async with await _conn() as conn:
            await loop._reap_orphans(conn)

    run(go())
    with psycopg.connect(TEST_URL) as conn:
        rows = dict(conn.execute("SELECT coalesce(claimed_by, '-') || ':' || id, status FROM tasks").fetchall())
    statuses = sorted(rows.values())
    assert statuses == ["retry", "retry", "running"]
    assert any(k.startswith("live-host") for k, v in rows.items() if v == "running")


def test_own_running_tasks_survive_clock_jump(db):
    """电脑休眠醒来后，本进程的心跳显得过期，但它自己正在跑的任务不能放回队列（否则会跑两份）。"""
    from app.worker import loop

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO m0_heartbeat (worker, started_at, beat_at) "
                     "VALUES (%s, now() - interval '1 hour', now() - interval '16 minutes')", (loop.WORKER_ID,))
        mine = conn.execute("INSERT INTO tasks (study_id, task_type, status, started_at, claimed_by) "
                            "VALUES (%s, 'write_card', 'running', now() - interval '30 minutes', %s) RETURNING id",
                            (db, loop.WORKER_ID)).fetchone()[0]
        stale = conn.execute("INSERT INTO tasks (study_id, task_type, status, started_at, claimed_by) "
                             "VALUES (%s, 'extract', 'running', now() - interval '30 minutes', %s) RETURNING id",
                             (db, loop.WORKER_ID)).fetchone()[0]

    async def go():
        async with await _conn() as conn:
            await loop._reap_orphans(conn)

    loop._RUNNING.add(mine)
    try:
        run(go())
    finally:
        loop._RUNNING.discard(mine)
    with psycopg.connect(TEST_URL) as conn:
        rows = dict(conn.execute("SELECT id, status FROM tasks WHERE id IN (%s, %s)", (mine, stale)).fetchall())
    assert rows == {mine: "running", stale: "retry"}  # 本进程没在跑的照样放回


def test_stages_advance_once_and_finish(db):
    """出场景卡的研究（v4.14 及以前发起的）：theme_cell → points → write_card → relate。"""
    from app.worker import loop

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE studies SET pipeline='cards' WHERE id=%s", (db,))
        conn.execute("INSERT INTO tasks (study_id, task_type, status) VALUES (%s, 'extract', 'done')", (db,))

    async def advance_twice():
        # 两个连接同时推进，模拟两个任务同时做完
        async with await _conn() as a, await _conn() as b:
            await asyncio.gather(loop._advance(a, db), loop._advance(b, db))

    def finish(stage):
        with psycopg.connect(TEST_URL, autocommit=True) as conn:
            conn.execute("UPDATE tasks SET status='done' WHERE study_id=%s AND task_type=%s", (db, stage))

    def stage_counts():
        with psycopg.connect(TEST_URL) as conn:
            return dict(conn.execute(
                "SELECT task_type, count(*) FROM tasks WHERE study_id=%s AND task_type <> 'extract' GROUP BY 1", (db,)
            ).fetchall())

    run(advance_twice())
    assert stage_counts() == {"theme_cell": 1}  # 同时推进也只建一个
    finish("theme_cell")
    run(advance_twice())
    assert stage_counts() == {"theme_cell": 1, "points": 1}
    finish("points")
    run(advance_twice())
    assert stage_counts() == {"theme_cell": 1, "points": 1, "write_card": 1}
    finish("write_card")
    run(advance_twice())
    finish("relate")
    run(advance_twice())
    with psycopg.connect(TEST_URL) as conn:
        status, summary = conn.execute("SELECT status, error_summary FROM studies WHERE id=%s", (db,)).fetchone()
    # 没有要点达到门槛、一张卡都没出：主题总览照样有内容，不算出错
    assert status == "done" and summary is None

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE studies SET status='running' WHERE id=%s", (db,))
        conn.execute("UPDATE tasks SET status='failed' WHERE study_id=%s AND task_type='relate'", (db,))
    run(advance_twice())
    with psycopg.connect(TEST_URL) as conn:
        status, summary = conn.execute("SELECT status, error_summary FROM studies WHERE id=%s", (db,)).fetchone()
    assert status == "failed" and "多次失败" in summary


def test_idea_stages_advance_in_order(db):
    """出座舱 idea 的研究（v4.15 起新发起的）：theme_cell → voices → points → write_idea → relate；
    前一个阶段失败了就停在那里，研究算出错。"""
    from app.worker import loop

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        assert conn.execute("SELECT pipeline FROM studies WHERE id=%s", (db,)).fetchone()[0] == "ideas"
        conn.execute("INSERT INTO tasks (study_id, task_type, status) VALUES (%s, 'extract', 'done')", (db,))

    def advance():
        async def go():
            async with await _conn() as a, await _conn() as b:
                await asyncio.gather(loop._advance(a, db), loop._advance(b, db))
        run(go())

    def stages():
        with psycopg.connect(TEST_URL) as conn:
            return [r[0] for r in conn.execute(
                "SELECT task_type FROM tasks WHERE study_id=%s AND task_type <> 'extract' ORDER BY id", (db,)).fetchall()]

    def finish(stage, status="done"):
        with psycopg.connect(TEST_URL, autocommit=True) as conn:
            conn.execute("UPDATE tasks SET status=%s WHERE study_id=%s AND task_type=%s", (status, db, stage))

    order = ["theme_cell", "voices", "points", "write_idea", "relate", "overview"]
    for i, stage in enumerate(order):
        advance()
        assert stages() == order[: i + 1]
        finish(stage)
    advance()
    with psycopg.connect(TEST_URL) as conn:
        assert conn.execute("SELECT status FROM studies WHERE id=%s", (db,)).fetchone()[0] == "done"

    # 分级失败了：不往下推进，研究算出错
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DELETE FROM tasks WHERE study_id=%s AND task_type <> 'extract'", (db,))
        conn.execute("UPDATE studies SET status='running' WHERE id=%s", (db,))
    advance()
    finish("theme_cell")
    advance()
    finish("voices", "failed")
    advance()
    assert stages() == ["theme_cell", "voices"]
    with psycopg.connect(TEST_URL) as conn:
        status, summary = conn.execute("SELECT status, error_summary FROM studies WHERE id=%s", (db,)).fetchone()
    assert status == "failed" and "多次失败" in summary


def test_waits_while_tasks_active(db):
    from app.worker import loop

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO tasks (study_id, task_type, status) VALUES (%s, 'extract', 'retry')", (db,))

    async def go():
        async with await _conn() as conn:
            await loop._advance(conn, db)

    run(go())
    with psycopg.connect(TEST_URL) as conn:
        assert conn.execute("SELECT count(*) FROM tasks WHERE task_type='theme_cell'").fetchone()[0] == 0


def test_fetch_list_skips_reviews_outside_range(db, monkeypatch):
    """时间范围外的口碑只记列表信息，不派抓详情任务；列表照样翻到下一页（PLAN §5.1）。"""
    import app.worker.loop as loop

    page = {
        "rowcount": 30, "pagecount": 3,
        "list": [
            {"showId": "new1", "posttime": "2025-05-01", "userid": 7},
            {"showId": "old1", "posttime": "2019-05-01"},
            {"showId": "nodate"},
        ],
    }

    class FakeClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def fetch_review_list_page(self, autohome_id, page_no):
            return page

    async def no_wait():
        return None

    monkeypatch.setattr(loop, "AutohomeClient", FakeClient)
    monkeypatch.setattr(loop, "autohome_wait", no_wait)

    async def go():
        async with await _conn() as conn:
            await conn.execute("UPDATE studies SET review_years=3, review_since='2023-10-25' WHERE id=%s", (db,))
            await loop._handle_fetch_list(conn, {"study_id": db, "series_id": 1, "payload": {"page": 1}}, None)
            cur = await conn.execute("SELECT task_type, payload FROM tasks WHERE study_id=%s ORDER BY id", (db,))
            tasks = await cur.fetchall()
            cur = await conn.execute("SELECT count(*) FROM reviews")
            return tasks, (await cur.fetchone())[0]

    tasks, reviews = run(go())
    assert reviews == 3  # 三条都记下列表信息
    assert [(t, p.get("show_id"), p.get("page")) for t, p in tasks] == [("fetch_detail", "new1", None), ("fetch_list", None, 2)]


def test_fetch_list_keeps_purchase_purposes(db, monkeypatch):
    """列表里车主勾选的购车用途存下来，重翻时更新；接口没给这个字段时不覆盖已存的值（PLAN §5.1 v4.10）。"""
    import app.worker.loop as loop

    pages = [
        {"rowcount": 2, "pagecount": 1, "list": [
            {"showId": "p1", "posttime": "2022-05-01", "purposes": [{"id": 1, "name": "上下班"}, {"id": 3, "name": "接送小孩"}]},
            {"showId": "p2", "posttime": "2025-05-01", "purposes": []},
        ]},
        {"rowcount": 2, "pagecount": 1, "list": [{"showId": "p1", "posttime": "2022-05-01"}, {"showId": "p2", "purposes": []}]},
    ]

    class FakeClient:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def fetch_review_list_page(self, autohome_id, page_no):
            return pages.pop(0)

    async def no_wait():
        return None

    monkeypatch.setattr(loop, "AutohomeClient", FakeClient)
    monkeypatch.setattr(loop, "autohome_wait", no_wait)

    async def go():
        async with await _conn() as conn:
            for _ in range(2):
                await loop._handle_fetch_list(conn, {"study_id": db, "series_id": 1, "payload": {"page": 1}}, None)
            cur = await conn.execute("SELECT show_id, purposes FROM reviews ORDER BY show_id")
            return dict(await cur.fetchall())

    assert run(go()) == {"p1": ["上下班", "接送小孩"], "p2": []}


def test_model_pause_notice_clears_on_first_success(db, monkeypatch):
    """模型服务恢复后，重新接手的任务第一次调模型成功就清掉"暂停"提示，不等任务跑完（写卡要二三十分钟）。
    汽车之家的暂停提示不归模型调用管，照旧等任务做完再清。"""
    import httpx

    import app.worker.loop as loop
    from app.llm import client as llm

    real_client = httpx.AsyncClient
    ok = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
    monkeypatch.setattr(llm.httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=ok)), **kw))
    llm._breaker.update(fails=0, opened_at=None)
    seen = []

    async def handler(conn, task, settings):
        await llm.chat("https://gw.example.com/v1", "k", "flash", [{"role": "user", "content": "hi"}], max_tokens=5)
        await asyncio.sleep(0.3)  # 清提示在后台协程里
        cur = await conn.execute("SELECT error_summary FROM studies WHERE id=%s", (task["study_id"],))
        seen.append((await cur.fetchone())[0])

    monkeypatch.setitem(loop._HANDLERS, "write_card", handler)

    async def go(notice):
        async with await _conn() as conn:
            await conn.execute("DELETE FROM tasks WHERE study_id=%s", (db,))  # 阶段任务每个研究只能有一个
            await conn.execute("UPDATE studies SET error_summary=%s WHERE id=%s", (notice, db))
            cur = await conn.execute(
                "INSERT INTO tasks (study_id, task_type, payload, status) VALUES (%s, 'write_card', '{}', 'running') "
                "RETURNING id", (db,))
            task_id = (await cur.fetchone())[0]
        await loop._run_task({"id": task_id, "study_id": db, "series_id": None, "task_type": "write_card",
                              "payload": {}, "attempts": 0})
        async with await _conn() as conn:
            cur = await conn.execute("SELECT error_summary FROM studies WHERE id=%s", (db,))
            return (await cur.fetchone())[0]

    assert run(go(loop.BREAKER_NOTICE)) is None and seen == [None]  # 任务还在跑，提示已经清了
    assert run(go("汽车之家采集暂停：遇到验证码")) is None              # 任务做完时清
    assert seen[1] == "汽车之家采集暂停：遇到验证码"                     # 调模型成功不清它
    llm._breaker.update(fails=0, opened_at=None)
