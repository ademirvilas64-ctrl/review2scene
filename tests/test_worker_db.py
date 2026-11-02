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
    from app.worker import loop

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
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
