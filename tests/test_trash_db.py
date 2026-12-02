"""删除研究（PLAN v4.18，要 Postgres，同 test_pipeline_db.py 的 TEST_DATABASE_URL）：
放进最近删除 → 各处不出现 → 撤销 / 恢复后原样；还在研究的停下；删了满 3 天的彻底删除，车主口碑留着。"""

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
def env(make_client):
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    client = make_client(DATABASE_URL=TEST_URL)
    from app.migrations import run as migrate

    migrate()
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO series (id, autohome_id, name, brand) VALUES (7, 7, 'ES8', '蔚来'), (8, 8, 'M9', '问界')")
        done = conn.execute(
            "INSERT INTO studies (short_id, series_ids, status, card_count) VALUES ('R2S-1', '{7}', 'done', 3) RETURNING id"
        ).fetchone()[0]
        running = conn.execute(
            "INSERT INTO studies (short_id, series_ids, status) VALUES ('R2S-2', '{8}', 'running') RETURNING id"
        ).fetchone()[0]
        other = conn.execute(
            "INSERT INTO studies (short_id, series_ids, status, card_count) VALUES ('R2S-3', '{7}', 'done', 1) RETURNING id"
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO card_marks (study_id, ident, snap_no, marker_name) VALUES (%s, 'a', 'R2S-1-01', '张三'), "
            "(%s, 'b', 'R2S-1-02', '张三')",
            (done, done),
        )
        conn.execute("UPDATE card_marks SET exported_at = now() WHERE ident = 'b'")
        conn.execute(
            "INSERT INTO tasks (study_id, series_id, task_type, status) VALUES (%s, 8, 'fetch_detail', 'pending'), "
            "(%s, 8, 'extract', 'running')",
            (running, running),
        )
        conn.execute(
            "INSERT INTO reviews (autohome_id, series_id, show_id, platform) VALUES (7, 7, 'r1', 'autohome')"
        )
    return {"client": client, "done": done, "running": running, "other": other}


def _ids(client) -> list[int]:
    return [s["id"] for s in client.get("/api/studies").json()]


def test_delete_hides_everywhere_and_restore_brings_back(env):
    client, done, running, other = env["client"], env["done"], env["running"], env["other"]

    preview = client.post("/api/studies/delete-preview", json={"ids": [done, running]}).json()
    by_id = {it["id"]: it for it in preview["items"]}
    assert by_id[done]["marks"] == 2 and by_id[done]["unexported"] == 1 and not by_id[done]["active"]
    assert by_id[running]["active"] and preview["restore_days"] == 3
    assert by_id[done]["series"] == ["ES8"] and by_id[done]["card_count"] == 3
    assert client.get("/api/marks/summary").json()["total"] == 2

    r = client.post("/api/studies/delete", json={"ids": [done, running], "name": "张三", "code": "abcd1234"})
    assert sorted(r.json()["deleted"]) == sorted([done, running])
    # 再删一次不算
    assert client.post("/api/studies/delete", json={"ids": [done]}).json()["deleted"] == []

    assert _ids(client) == [other]
    assert client.get("/api/studies/search", params={"q": "R2S-1"}).json()["ids"] == []
    assert client.get("/api/marks/summary").json()["total"] == 0
    assert client.get("/api/marks").json()["all"] == 0
    merged = client.get("/api/merged/cards", params={"studies": f"{done},{other}"}).json()
    assert [s["id"] for s in merged["studies"]] == [other] and merged["deleted"] == ["R2S-1"]
    assert client.get("/api/status").json()["tasks"]["studies"] == 0

    trash = client.get("/api/studies/deleted").json()["items"]
    assert {it["id"] for it in trash} == {done, running} and trash[0]["deleted_by"] == "张三"
    progress = client.get(f"/api/studies/{done}/progress").json()
    assert progress["deleted"]["by"] == "张三" and progress["deleted"]["restorable"] is True

    # 还在研究的停下：没开始的任务删掉，研究记成出错
    with psycopg.connect(TEST_URL) as conn:
        tasks = conn.execute("SELECT task_type, status FROM tasks WHERE study_id=%s", (running,)).fetchall()
        status, summary = conn.execute("SELECT status, error_summary FROM studies WHERE id=%s", (running,)).fetchone()
    assert tasks == [("extract", "running")] and status == "failed" and "已停下" in summary

    assert sorted(client.post("/api/studies/restore", json={"ids": [done, running]}).json()["restored"]) == sorted([done, running])
    assert sorted(_ids(client)) == sorted([done, running, other])
    assert client.get("/api/marks/summary").json()["total"] == 2
    assert client.get("/api/studies/deleted").json()["items"] == []
    assert client.get(f"/api/studies/{done}/progress").json()["deleted"] is None


def test_purge_after_three_days_keeps_reviews(env):
    client, done = env["client"], env["done"]
    client.post("/api/studies/delete", json={"ids": [done]})
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE studies SET deleted_at = now() - interval '2 days 23 hours' WHERE id=%s", (done,))

    from app.db import aconnect
    from app.trash import purge_expired

    async def purge():
        async with await aconnect() as conn:
            return await purge_expired(conn)

    assert asyncio.run(purge()) == []  # 还差一小时
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE studies SET deleted_at = now() - interval '3 days 1 minute' WHERE id=%s", (done,))
    # 过了 3 天不能恢复，等着彻底删除
    assert client.post("/api/studies/restore", json={"ids": [done]}).json()["restored"] == []
    assert client.get("/api/studies/deleted").json()["items"] == []
    assert asyncio.run(purge()) == [done]
    with psycopg.connect(TEST_URL) as conn:
        assert conn.execute("SELECT count(*) FROM studies WHERE id=%s", (done,)).fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM card_marks WHERE study_id=%s", (done,)).fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM reviews WHERE series_id=7").fetchone()[0] == 1
    assert client.get(f"/api/studies/{done}/progress").status_code == 404


def test_deleted_study_tasks_are_not_claimed(env):
    from app.db import aconnect
    from app.worker import loop

    client, running = env["client"], env["running"]
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE tasks SET status='pending' WHERE study_id=%s", (running,))
        conn.execute("UPDATE studies SET deleted_at = now() WHERE id=%s", (running,))

    async def claim():
        async with await aconnect() as conn:
            return await loop._claim_task(conn, ("fetch_detail", "extract"))

    assert asyncio.run(claim()) is None
