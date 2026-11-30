"""卡片标记、入库候选、多研究合并查看（PLAN §7.9、§7.10 v4.12）：连真实 Postgres 跑接口。

和 test_pipeline_db.py 一样默认跳过，起临时库、设 TEST_DATABASE_URL 再跑（命令见那个文件开头）。
"""

import asyncio
import io
from datetime import datetime
from urllib.parse import unquote

import psycopg
import pytest
from openpyxl import load_workbook

from app.export import MARK_COLUMNS, VOICE_COLUMNS, append_headers, main_headers
from test_pipeline_db import REVIEWS, TEST_URL, pipeline  # noqa: F401  pipeline 是夹具

pytestmark = pytest.mark.skipif(
    not TEST_URL or "test" not in TEST_URL.rsplit("/", 1)[-1], reason="需要 TEST_DATABASE_URL（库名含 test）")

GENERAL = "通用 / 特殊场景"
TRIP = "家庭 - 中长途出游"
ME = {"name": "小王", "code": "ab12cd34"}


def sql(query: str, params: tuple = ()) -> list[tuple]:
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else []


def settle(study_id: int) -> None:
    """研究跑完了（夹具直接调各阶段，研究状态还停在 pending，会被当成「重算中」）。"""
    sql("UPDATE studies SET status='done' WHERE id=%s", (study_id,))


def seed_study(short: str, cards: int, series: tuple[int, ...] = (101,)) -> int:
    """直接往库里放一个跑完的研究和 cards 张卡（不走流水线），给数量、筛选、分批这类测试用。"""
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        for sid in series:
            conn.execute(
                "INSERT INTO series (id, autohome_id, name, brand) VALUES (%s, %s, %s, '测试') ON CONFLICT DO NOTHING",
                (sid, sid, f"车型{sid}"))
        study_id = conn.execute(
            "INSERT INTO studies (short_id, series_ids, status, card_count) VALUES (%s, %s, 'done', %s) RETURNING id",
            (short, list(series), cards)).fetchone()[0]
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO cards (study_id, short_no, card_no, theme, polarity, direction, main_scene, point, title, "
                "story, pain, relation, review_count, owner_count, value_theme) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                [(study_id, i, f"{short}-{i:02d}", f"主题{i % 5}", "满意" if i % 2 else "不满", "正向" if i % 2 else "负向",
                  TRIP if i % 3 == 0 else GENERAL, f"要点{i}", f"{short} 第 {i} 张", f"[标题]\n\n第 {i} 张的故事。\n\n第二段。",
                  "痛点", ("新卡", "有相关")[i % 2], i, max(1, i // 2), "省心") for i in range(1, cards + 1)],
            )
        for sid in series:
            conn.execute(
                "INSERT INTO card_vehicles (card_id, series_id, review_count, owner_count) "
                "SELECT id, %s, review_count, owner_count FROM cards WHERE study_id=%s", (sid, study_id))
    return study_id


def card_ids(client, study_id: int) -> dict[str, int]:
    """标题 → 卡 id。"""
    return {c["title"]: c["id"] for c in client.get(f"/api/studies/{study_id}/cards").json()["items"]}


def mark(client, ids: list[int], **who) -> dict:
    res = client.post("/api/marks", json={"card_ids": ids, **(who or ME)})
    assert res.status_code == 200, res.text
    return res.json()


def candidates(client, **params) -> dict:
    res = client.get("/api/marks", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def by_study(client, *ids: int) -> dict:
    return client.get("/api/marks/by-study", params={"studies": ",".join(map(str, ids))}).json()


# ── B1 标记 ─────────────────────────────────────────────────────────────────

def test_mark_unmark_restore(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    settle(study_id)
    ids = card_ids(client, study_id)
    park, fridge, view, rear = (ids[t] for t in (
        "窄车位停好后，家人下车难", "长途带娃路上的冷饮与温水", "大车停车，全景影像帮大忙", "后排两个孩子也宽松"))

    out = mark(client, [park, fridge])
    assert (out["marked"], out["already"], out["rejected"], out["limit"]) == ([park, fridge], [], [], 100)
    # 别人再标同一张：不重复，记的还是先点的那位
    again = mark(client, [park, view], name="小李", code="ffff0000")
    assert (again["marked"], again["already"]) == ([view], [park])

    state = by_study(client, study_id)
    assert state["limit"] == 100 and state["studies"][str(study_id)] == {"count": 3, "gone": 0, "changed": 0}
    marks = {m["card_id"]: m for m in state["marks"]}
    assert set(marks) == {park, fridge, view}
    assert marks[park]["label"] == "小王" and marks[view]["label"] == "小李" and marks[park]["marked_at"]
    assert client.get("/api/marks/summary").json() == {"total": 3, "attention": 0}

    # 取消：列表里没了；撤销：原样回来，标记人和时间不变
    removed = client.post("/api/marks/remove", json={"card_ids": [park]}).json()["removed"]
    assert removed == [marks[park]["id"]]
    assert {m["card_id"] for m in by_study(client, study_id)["marks"]} == {fridge, view}
    assert client.get("/api/marks/summary").json()["total"] == 2
    assert client.post("/api/marks/remove", json={"card_ids": [park]}).json() == {"removed": []}
    back = client.post("/api/marks/restore", json={"mark_ids": removed}).json()
    assert (back["restored"], back["rejected"]) == (removed, [])
    restored = {m["card_id"]: m for m in by_study(client, study_id)["marks"]}[park]
    assert (restored["id"], restored["label"], restored["marked_at"]) == (
        marks[park]["id"], "小王", marks[park]["marked_at"])

    # 取消后别人重新标：算一次新的标记，记新的人和时间，还是同一行
    client.post("/api/marks/remove", json={"mark_ids": removed})
    renewed = mark(client, [park], name="", code="zz99aaaa")
    assert renewed["marked"] == [park]
    fresh = {m["card_id"]: m for m in by_study(client, study_id)["marks"]}[park]
    assert fresh["id"] == marks[park]["id"] and fresh["label"] == "未署名（浏览器 ZZ99）"
    assert fresh["marked_at"] > marks[park]["marked_at"]

    # 称呼最多留 20 个字
    mark(client, [rear], name="名" * 30, code="")
    assert {m["card_id"]: m for m in by_study(client, study_id)["marks"]}[rear]["name"] == "名" * 20

    # 标记不改卡片本身
    assert card_ids(client, study_id) == ids
    assert sql("SELECT count(*) FROM cards WHERE study_id=%s", (study_id,)) == [(4,)]

    # 参数不对的
    assert client.post("/api/marks/remove", json={}).status_code == 400
    assert client.post("/api/marks", json={"card_ids": [999999], **ME}).status_code == 409
    assert client.post("/api/marks", json={"card_ids": [], **ME}).status_code == 422
    assert client.post("/api/marks", json={"card_ids": [park], "name": "x", "code": "有 空格"}).status_code == 422
    assert client.post("/api/marks", json={"card_ids": [park], "name": "名" * 61, "code": ""}).status_code == 422


def test_limit_100_per_study(pipeline):
    client = pipeline["client"]
    big = seed_study("R2S-2", 102)
    other = seed_study("R2S-3", 3)
    ids = [c["id"] for c in client.get(f"/api/studies/{big}/cards").json()["items"]]
    assert len(ids) == 102

    out = mark(client, ids[:101])
    assert len(out["marked"]) == 100 and out["rejected"] == [ids[100]]
    assert out["full_studies"] == [{"id": big, "short_id": "R2S-2"}]
    assert by_study(client, big)["studies"][str(big)]["count"] == 100
    # 标满的只是这个研究，别的研究照常标
    assert len(mark(client, [c for c in card_ids(client, other).values()])["marked"]) == 3
    # 已经标过的再点一次不算超限
    assert mark(client, ids[:2])["already"] == ids[:2]

    # 取消一张腾出位置，才能再标；这时撤销刚才取消的那张会被拒绝（又满了）
    removed = client.post("/api/marks/remove", json={"card_ids": [ids[0]]}).json()["removed"]
    assert mark(client, [ids[100], ids[101]])["marked"] == [ids[100]]
    back = client.post("/api/marks/restore", json={"mark_ids": removed}).json()
    assert (back["restored"], back["rejected"], back["limit"]) == ([], removed, 100)
    assert by_study(client, big)["studies"][str(big)]["count"] == 100
    assert candidates(client, study=big)["total"] == 100


def test_concurrent_marks(pipeline):
    """多人同时标记（B4）：同一张卡只留一条标记；抢最后一个名额只有一个人标上。"""
    import httpx

    client = pipeline["client"]
    small = seed_study("R2S-2", 3)
    big = seed_study("R2S-3", 106)
    one = next(iter(card_ids(client, small).values()))
    ids = [c["id"] for c in client.get(f"/api/studies/{big}/cards").json()["items"]]
    assert len(mark(client, ids[:99])["marked"]) == 99

    async def together(bodies: list[dict]) -> list[dict]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://test") as http:
            answers = await asyncio.gather(*(http.post("/api/marks", json=body) for body in bodies))
        assert [a.status_code for a in answers] == [200] * len(bodies)
        return [a.json() for a in answers]

    # 8 个人同时标同一张
    out = asyncio.run(together([{"card_ids": [one], "name": f"同事{n}", "code": f"code{n:04d}"} for n in range(8)]))
    assert sorted(len(o["marked"]) for o in out) == [0] * 7 + [1]
    assert sum(o["already"] == [one] for o in out) == 7
    assert sql("SELECT count(*) FROM card_marks WHERE card_id=%s", (one,)) == [(1,)]
    assert candidates(client, study=small)["total"] == 1

    # 6 个人同时各标一张不同的卡，研究里只剩 1 个名额
    out = asyncio.run(together([{"card_ids": [ids[99 + n]], "name": f"同事{n}", "code": f"code{n:04d}"} for n in range(6)]))
    assert sorted(len(o["marked"]) for o in out) == [0] * 5 + [1]
    assert sum(len(o["rejected"]) for o in out) == 5
    assert all(o["full_studies"] == [{"id": big, "short_id": "R2S-3"}] for o in out if o["rejected"])
    assert by_study(client, big)["studies"][str(big)]["count"] == 100
    assert candidates(client, study=big)["total"] == 100


# ── B2 入库候选 ──────────────────────────────────────────────────────────────

def test_candidates_across_studies(pipeline, monkeypatch):
    """3 个研究各标 10 张：汇总正好 30 张、不重复；筛选、排序、分批。"""
    client = pipeline["client"]
    studies = [seed_study("R2S-4", 12, (101,)), seed_study("R2S-6", 12, (102,)), seed_study("R2S-8", 12, (101, 102))]
    who = [{"name": "小王", "code": "ab12cd34"}, {"name": "小李", "code": "ffff0000"}, {"name": "", "code": "zz99aaaa"}]
    for study_id, person in zip(studies, who):
        ids = [c["id"] for c in client.get(f"/api/studies/{study_id}/cards").json()["items"]][:10]
        assert len(mark(client, ids, **person)["marked"]) == 10
    # 同一张卡再标一次、从另一个浏览器标：不会多出来
    mark(client, ids, name="路人", code="")

    data = candidates(client)
    assert (data["total"], data["all"], data["exportable"], data["skipped"], data["attention"]) == (30, 30, 30, 0, 0)
    assert data["next_cursor"] is None and data["limit"] == 100 and (data["sort"], data["desc"]) == ("marked", True)
    items = data["items"]
    assert len({i["id"] for i in items}) == 30 and len({i["card_id"] for i in items}) == 30
    assert client.get("/api/marks/summary").json() == {"total": 30, "attention": 0}

    one = next(i for i in items if i["no"] == "R2S-8-03")
    assert one["study"] == {"id": studies[2], "short_id": "R2S-8"} and one["state"] == "ok"
    assert (one["title"], one["scene"], one["theme"], one["need"]) == ("R2S-8 第 3 张", TRIP, "主题3", "省心")
    assert (one["story_preview"], one["point"]) == ("第 3 张的故事。", "要点3")
    assert (one["review_count"], one["owner_count"], one["relation"]) == (3, 1, "有相关")
    assert sorted(v["name"] for v in one["vehicles"]) == ["蔚来ES8", "问界M9"] and one["vehicles"][0]["reviews"] == 3
    assert one["marker"]["label"] == "未署名（浏览器 ZZ99）" and one["marked_at"] and one["exported_at"] is None

    # 各筛选项后面的数量
    facets = data["facets"]
    assert [(f["label"], f["count"]) for f in facets["study"]] == [("R2S-4", 10), ("R2S-6", 10), ("R2S-8", 10)]
    assert {f["label"]: f["count"] for f in facets["veh"]} == {"问界M9": 20, "蔚来ES8": 20}
    assert {f["value"]: f["count"] for f in facets["scene"]} == {TRIP: 9, GENERAL: 21}
    assert {f["value"]: f["count"] for f in facets["rel"]} == {"新卡": 15, "有相关": 15}
    assert {f["value"]: f["count"] for f in facets["by"]} == {"小王": 10, "小李": 10, "#zz99aaaa": 10}
    assert {f["value"]: f["count"] for f in facets["time"]} == {"today": 30, "7": 30, "30": 30}
    assert facets["state"] == [{"value": "ok", "label": "正常", "count": 30}] and facets["new"] == 30

    # 筛选
    assert candidates(client, study=studies[1])["total"] == 10
    by_car = candidates(client, veh=101)
    assert by_car["total"] == 20 and {i["study"]["short_id"] for i in by_car["items"]} == {"R2S-4", "R2S-8"}
    assert by_car["all"] == 30
    # 换了车型筛选，「研究」那一项后面的数量跟着变，「来源车型」自己的不变
    assert [(f["label"], f["count"]) for f in by_car["facets"]["study"]] == [("R2S-4", 10), ("R2S-8", 10)]
    assert {f["label"]: f["count"] for f in by_car["facets"]["veh"]} == {"问界M9": 20, "蔚来ES8": 20}
    trip = candidates(client, scene=TRIP)
    assert trip["total"] == 9 and {i["scene"] for i in trip["items"]} == {TRIP}
    assert candidates(client, rel="新卡", study=studies[0])["total"] == 5
    assert candidates(client, by="小李")["total"] == 10 and candidates(client, by="#zz99aaaa")["total"] == 10
    assert candidates(client, t="today")["total"] == 30 and candidates(client, state="ok")["total"] == 30
    assert candidates(client, state="attention")["total"] == 0 and candidates(client, new="true")["total"] == 30
    today = datetime.now().astimezone().date()
    assert candidates(client, since=str(today), until=str(today))["total"] == 30
    assert candidates(client, until="2020-01-01")["total"] == 0
    assert client.get("/api/marks", params={"state": "乱写"}).status_code == 422
    assert client.get("/api/marks", params={"sort": "乱写"}).status_code == 422

    # 排序
    # 默认：新标的在前；一次标的一批时间相同，按标的先后
    stamps = [i["marked_at"] for i in items]
    assert stamps == sorted(stamps, reverse=True)
    assert [i["no"] for i in items[:10]] == [f"R2S-8-{n:02d}" for n in range(1, 11)]
    by_reviews = candidates(client, sort="reviews")
    counts = [i["review_count"] for i in by_reviews["items"]]
    assert counts == sorted(counts, reverse=True) and by_reviews["desc"] is True
    asc = candidates(client, sort="reviews", dir="asc")
    assert [i["review_count"] for i in asc["items"]] == sorted(counts) and asc["desc"] is False
    by_no = [i["no"] for i in candidates(client, sort="study")["items"]]
    assert by_no == sorted(by_no) and by_no[0] == "R2S-4-01"
    assert [i["scene"] for i in candidates(client, sort="scene")["items"]][:9] == [TRIP] * 9
    names = [i["vehicles"][0]["name"] for i in candidates(client, sort="vehicle")["items"]]
    assert names == sorted(names)

    # 分批：一批一批取完，和一次取完的顺序一样，不重不漏
    monkeypatch.setattr("app.api.marks.PAGE_SIZE", 7)
    for params in ({}, {"sort": "reviews"}, {"sort": "scene", "veh": 101}):
        whole = [i["id"] for i in (by_car if params.get("veh") else data)["items"]]
        if "sort" in params:
            monkeypatch.setattr("app.api.marks.PAGE_SIZE", 100)
            whole = [i["id"] for i in candidates(client, **params)["items"]]
            monkeypatch.setattr("app.api.marks.PAGE_SIZE", 7)
        got, cursor, rounds = [], 0, 0
        while cursor is not None:
            page = candidates(client, cursor=cursor, **params)
            assert len(page["items"]) <= 7 and page["total"] == len(whole)
            got += [i["id"] for i in page["items"]]
            cursor, rounds = page["next_cursor"], rounds + 1
        assert got == whole and rounds == -(-len(whole) // 7)

    # 在候选页直接取消一张
    client.post("/api/marks/remove", json={"mark_ids": [whole[0]]})
    monkeypatch.setattr("app.api.marks.PAGE_SIZE", 100)
    assert candidates(client)["total"] == 29


# ── B4 重算 ─────────────────────────────────────────────────────────────────

def test_recompute_keeps_marks(pipeline):
    """研究重算：旧卡全删、重新排号。标记按身份键跟到新卡上；编号变了、原卡没了都看得出来。"""
    client, study_id = pipeline["client"], pipeline["study_id"]
    settle(study_id)
    before = card_ids(client, study_id)
    numbers = {c["title"]: c["no"] for c in client.get(f"/api/studies/{study_id}/cards").json()["items"]}
    mark(client, list(before.values()))
    first = {i["title"]: i for i in candidates(client)["items"]}
    assert {i["state"] for i in first.values()} == {"ok"}

    # ① 原样重算：卡 id 全换了，标记还在、还对着同一张卡、标记人和时间不变，提示「重算过」
    asyncio.run(pipeline["run_all"]())
    after = card_ids(client, study_id)
    assert set(after) == set(before) and not set(after.values()) & set(before.values())
    data = candidates(client)
    assert (data["total"], data["attention"], data["skipped"]) == (4, 4, 0)
    for item in data["items"]:
        old = first[item["title"]]
        assert item["card_id"] == after[item["title"]] and item["id"] == old["id"]
        assert (item["state"], item["change"], item["change_from"]) == ("changed", "rewritten", None)
        assert (item["no"], item["marked_at"], item["marker"]) == (numbers[item["title"]], old["marked_at"], old["marker"])
    stats = by_study(client, study_id)
    assert stats["studies"][str(study_id)] == {"count": 4, "gone": 0, "changed": 4}
    assert {m["card_id"] for m in stats["marks"]} == set(after.values())
    assert client.get("/api/marks/summary").json() == {"total": 4, "attention": 4}

    # 「知道了」之后恢复正常
    acked = client.post("/api/marks/ack", json={"mark_ids": [i["id"] for i in data["items"]]}).json()["acked"]
    assert len(acked) == 4 and candidates(client)["attention"] == 0
    assert {i["state"] for i in candidates(client)["items"]} == {"ok"}

    # ② 口碑范围收窄后重算：冰箱卡没了，其余的卡往前排、编号变了
    sql("UPDATE studies SET review_years=1, review_since='2026-07-03' WHERE id=%s", (study_id,))
    asyncio.run(pipeline["run_all"]())
    now = {c["title"]: c for c in client.get(f"/api/studies/{study_id}/cards").json()["items"]}
    assert "长途带娃路上的冷饮与温水" not in now and "窄车位停好后，家人下车难" in now
    data = candidates(client)
    items = {i["title"]: i for i in data["items"]}
    assert (data["total"], data["exportable"], data["skipped"]) == (4, len(now), 4 - len(now))
    gone = items["长途带娃路上的冷饮与温水"]
    # 原卡不在了：标记还在，留着标记时的编号、标题、场景、主题，能看出是哪张
    assert (gone["state"], gone["card_id"], gone["no"]) == ("gone", None, numbers["长途带娃路上的冷饮与温水"])
    assert gone["scene"] == TRIP and gone["theme"] == "车载冰箱" and gone["review_count"] is None
    assert sorted(v["name"] for v in gone["vehicles"]) == ["蔚来ES8", "问界M9"]
    assert gone["story_preview"] == "" and gone["id"] == first[gone["title"]]["id"]
    # 全景影像卡原来是 03，前面少了一张，往前排成了 01：提示里带着原编号
    view = items["大车停车，全景影像帮大忙"]
    assert view["card_id"] == now[view["title"]]["id"] and view["no"] == now[view["title"]]["no"] == "R2S-1-01"
    assert numbers[view["title"]] == "R2S-1-03"
    assert (view["state"], view["change"], view["change_from"]) == ("changed", "renumbered", "R2S-1-03")
    # 窄车位卡编号碰巧没变：只提示重算过
    park = items["窄车位停好后，家人下车难"]
    assert (park["no"], park["state"], park["change"], park["change_from"]) == (
        numbers[park["title"]], "changed", "rewritten", None)
    assert data["attention"] == 4 and candidates(client, state="gone")["total"] == 4 - len(now)
    assert candidates(client, state="attention")["total"] == 4
    assert {f["value"] for f in data["facets"]["state"]} == {"changed", "gone"}
    stats = by_study(client, study_id)["studies"][str(study_id)]
    assert (stats["count"], stats["gone"], stats["changed"]) == (4, 4 - len(now), len(now))

    # ③ 研究正在重算的那一会儿：卡暂时没了的显示「重算中」，不报「原卡不在了」
    sql("UPDATE studies SET status='running' WHERE id=%s", (study_id,))
    assert {i["title"]: i["state"] for i in candidates(client)["items"]}[gone["title"]] == "pending"
    assert candidates(client, state="gone")["total"] == 0
    assert by_study(client, study_id)["studies"][str(study_id)]["gone"] == 0
    settle(study_id)

    # ④ 范围改回去再重算：冰箱卡回来了，之前的标记自动重新对上（标记没丢）
    sql("UPDATE studies SET review_years=NULL, review_since=NULL WHERE id=%s", (study_id,))
    asyncio.run(pipeline["run_all"]())
    final = card_ids(client, study_id)
    data = candidates(client)
    assert (data["total"], data["exportable"]) == (4, 4)
    for item in data["items"]:
        assert item["card_id"] == final[item["title"]] and item["state"] == "changed"
        assert item["id"] == first[item["title"]]["id"] and item["marked_at"] == first[item["title"]]["marked_at"]
    back = {i["title"]: i for i in data["items"]}
    # 冰箱卡编号和标记时一样：只提示重算过；全景影像卡没点过「知道了」、编号又变回了最初的：不再提示编号变了
    assert (back[gone["title"]]["change"], back[gone["title"]]["no"]) == ("rewritten", numbers[gone["title"]])
    assert (back[view["title"]]["no"], back[view["title"]]["change"], back[view["title"]]["change_from"]) == (
        "R2S-1-03", "rewritten", None)

    # 取消了的标记不会因为重算又冒出来
    client.post("/api/marks/remove", json={"mark_ids": [back[park["title"]]["id"]]})
    asyncio.run(pipeline["run_all"]())
    assert park["title"] not in {i["title"] for i in candidates(client)["items"]}
    assert candidates(client)["total"] == 3


# ── B3 导出 ─────────────────────────────────────────────────────────────────

def export(client, **body):
    res = client.post("/api/marks/export", json=body)
    assert res.status_code == 200, res.text
    book = load_workbook(io.BytesIO(res.content))
    sheets = {ws.title: [[c if c is not None else "" for c in row] for row in ws.iter_rows(values_only=True)]
              for ws in book.worksheets}
    return res, sheets


def test_export_candidates(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    settle(study_id)
    ids = card_ids(client, study_id)
    park, fridge = ids["窄车位停好后，家人下车难"], ids["长途带娃路上的冷饮与温水"]
    # 停车卡当作「补证据」（场景库里已有 68 号卡讲这件事）
    sql("UPDATE cards SET relation='补证据', relation_refs='[{\"id\": \"68\", \"title\": \"停进狭小的车位\"}]' WHERE id=%s",
        (park,))
    extra = seed_study("R2S-9", 2)
    mark(client, list(ids.values()))
    mark(client, list(card_ids(client, extra).values()), name="小李", code="")
    assert client.post("/api/marks/export", json={"filters": {"study": 99999}}).status_code == 400

    res, sheets = export(client)
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    assert unquote(res.headers["content-disposition"]).endswith(f"入库候选_{today}_6张.xlsx")
    assert list(sheets) == ["新增候选", "追加证据清单", "导出说明"]
    headers = sheets["新增候选"][0]
    assert headers == main_headers(False, marks=True) and "车主昵称" not in headers
    assert headers[-6:] == VOICE_COLUMNS + MARK_COLUMNS
    rows = [dict(zip(headers, r)) for r in sheets["新增候选"][1:]]
    # 5 张新增候选（跨两个研究），补证据的停车卡不在这张表里；顺序和页面一致
    page = [i for i in candidates(client)["items"] if i["relation"] != "补证据"]
    assert [r["编号"] for r in rows] == [i["no"] for i in page] and len(rows) == 5
    assert {r["研究编号"] for r in rows} == {"R2S-1", "R2S-9"}
    assert sheets["追加证据清单"][0] == append_headers(False)
    evidence = [dict(zip(sheets["追加证据清单"][0], r)) for r in sheets["追加证据清单"][1:]]
    assert len(evidence) == 1 and "窄车位停好后，家人下车难" in evidence[0].values() and "68" in map(str, evidence[0].values())

    # 典型原声：车主原话逐字摘录；两条支持的来自不同车主；默认不带昵称
    bodies = [body for _, _, _, sections in REVIEWS for _, _, body in sections]
    authors = [author for _, author, _, _ in REVIEWS]
    fridge_row = next(r for r in rows if r["标题"] == "长途带娃路上的冷饮与温水")
    voices = [fridge_row["典型原声 1"], fridge_row["典型原声 2"]]
    assert all(voices) and voices[0] != voices[1] and fridge_row["反向声音"] == ""
    for voice in voices:
        quote, by, link = voice.split("\n")
        assert any(quote.strip("…") in body for body in bodies)
        assert by.startswith("—— 问界M9 2026款，2026-07") and link.startswith("https://")
        assert not any(a[:3] in by for a in authors)
    view_row = next(r for r in rows if r["标题"] == "大车停车，全景影像帮大忙")
    assert view_row["典型原声 1"] and view_row["反向声音"]
    assert any(view_row["反向声音"].split("\n")[0].strip("…") in body for body in bodies)
    assert all(r["标记人"] in ("小王", "小李") and r["标记时间"].startswith(today) for r in rows)
    assert {r["上次导出时间"] for r in rows} == {""}

    notes = dict(sheets["导出说明"][1:])
    assert sheets["导出说明"][0] == ["项目", "内容"]
    assert notes["筛选条件"] == "无（全部入库候选）" and notes["新增候选"].startswith("5 张")
    assert notes["追加证据清单"].startswith("1 张补证据卡，1 行") and notes["没导出的标记"] == "无"
    assert notes["车主昵称"] == "不包含" and notes["排序"].startswith("标记时间（从大到小")

    # 导出过的记下时间：再导一次能看到上次导出时间；「只看还没导出过的」里没有了
    data = candidates(client)
    assert all(i["exported_at"] for i in data["items"]) and data["facets"]["new"] == 0
    assert client.post("/api/marks/export", json={"filters": {"new": True}}).status_code == 400
    _, sheets = export(client, nickname=True)
    headers = sheets["新增候选"][0]
    assert headers == main_headers(True, marks=True) and headers[-1] == "车主昵称"
    rows = [dict(zip(headers, r)) for r in sheets["新增候选"][1:]]
    assert all(r["上次导出时间"].startswith(today) for r in rows)
    fridge_named = next(r for r in rows if r["标题"] == "长途带娃路上的冷饮与温水")
    assert fridge_named["车主昵称"] and fridge_named["典型原声 1"] != fridge_row["典型原声 1"]
    assert fridge_named["典型原声 1"].split("\n")[1].startswith(fridge_row["典型原声 1"].split("\n")[1] + "，")
    assert sheets["追加证据清单"][0] == append_headers(True)
    assert dict(sheets["导出说明"][1:])["车主昵称"].startswith("包含")

    # 页面发来的筛选（没选的项是 null）、只导勾选的几行、筛选结果和页面一致
    full = {"veh": None, "study": extra, "scene": None, "rel": None, "t": None, "since": None, "until": None,
            "by": None, "state": None, "new": False, "sort": "study", "dir": None}
    _, sheets = export(client, filters=full)
    assert [r[0] for r in sheets["新增候选"][1:]] == ["R2S-9-01", "R2S-9-02"]
    notes = dict(sheets["导出说明"][1:])
    assert notes["筛选条件"] == "研究：R2S-9" and notes["排序"].startswith("研究编号（从小到大")
    picked = [i["id"] for i in data["items"] if i["card_id"] in (fridge, park)]
    _, sheets = export(client, mark_ids=picked)
    assert [r[1] for r in sheets["新增候选"][1:]] == ["长途带娃路上的冷饮与温水"] and len(sheets["追加证据清单"]) == 2
    assert "只导出勾选的 2 行" in dict(sheets["导出说明"][1:])["筛选条件"]

    # 原卡不在了的标记没有内容可导：写进导出说明，不悄悄丢掉
    sql("DELETE FROM cards WHERE id=%s", (fridge,))
    _, sheets = export(client, filters={"study": study_id})
    notes = dict(sheets["导出说明"][1:])
    assert notes["没导出的标记"].startswith("1 张：") and "长途带娃路上的冷饮与温水（原卡不在了）" in notes["没导出的标记"]
    assert "长途带娃路上的冷饮与温水" not in [r[1] for r in sheets["新增候选"][1:]]
    assert client.post("/api/marks/export", json={"filters": {"state": "gone"}}).status_code == 400


def test_export_has_no_missing_required_columns(pipeline):
    """流水线写出来的卡：必填列都有内容（允许为空的列见 app.export.OPTIONAL_COLUMNS）。"""
    client, study_id = pipeline["client"], pipeline["study_id"]
    settle(study_id)
    mark(client, list(card_ids(client, study_id).values()))
    _, sheets = export(client)
    notes = dict(sheets["导出说明"][1:])
    # 样例里两张卡只有一位车主，凑不出第二条不同车主的原声：只允许缺这一列
    lines = notes["必填列缺失（新增候选）"].split("\n")[1:]
    assert all(line.split(" 缺：")[1] == "典型原声 2" for line in lines), notes["必填列缺失（新增候选）"]
    assert len(lines) <= 2


# ── 多研究合并查看（§7.10） ───────────────────────────────────────────────────

def test_merged_cards(pipeline):
    client, study_id = pipeline["client"], pipeline["study_id"]
    settle(study_id)
    second = seed_study("R2S-6", 5, (102,))
    third = seed_study("R2S-8", 3, (101, 102))
    seed_study("R2S-9", 2)

    data = client.get("/api/merged/cards", params={"studies": f"{study_id},{second},{third}"}).json()
    assert [(s["id"], s["short_id"], s["cards"]) for s in data["studies"]] == [
        (study_id, "R2S-1", 4), (second, "R2S-6", 5), (third, "R2S-8", 3)]
    assert data["studies"][0]["vehicles"] == ["问界M9", "蔚来ES8"] and data["studies"][1]["vehicles"] == ["蔚来ES8"]
    assert data["total"] == 12 and len({c["id"] for c in data["items"]}) == 12
    assert {(c["study_id"], c["study_short"]) for c in data["items"]} == {
        (study_id, "R2S-1"), (second, "R2S-6"), (third, "R2S-8")}
    # 排列用的东西和单个研究的列表是同一套
    single = client.get(f"/api/studies/{study_id}/cards").json()
    # 合并页没有整页的 pipeline（几个研究可能不一样），每个研究各自带（v4.15）
    assert set(single) - {"study", "pipeline"} <= set(data)
    assert {s["pipeline"] for s in data["studies"]} <= {"cards", "ideas"}
    one = next(c for c in data["items"] if c["title"] == "窄车位停好后，家人下车难")
    listed = next(c for c in single["items"] if c["title"] == one["title"])
    assert one == listed and (one["study_id"], one["study_short"]) == (study_id, "R2S-1")

    # 顺序无关、重复的只算一次、不存在的研究跳过
    again = client.get("/api/merged/cards", params={"studies": f"{third},{study_id},{study_id},99999"}).json()
    assert again["total"] == 7 and len(again["studies"]) == 2
    assert client.get("/api/merged/cards").status_code == 400
    assert client.get("/api/merged/cards", params={"studies": "99999"}).status_code == 404
    assert client.get("/api/merged/cards", params={"studies": ",".join(map(str, range(1, 22)))}).status_code == 400

    # 合并查看里的标记和单个研究里的是同一份
    mark(client, [one["id"]])
    assert by_study(client, study_id, second, third)["studies"][str(study_id)]["count"] == 1
    assert candidates(client)["items"][0]["card_id"] == one["id"]

    # 勾选导出：跨研究，带研究编号和典型原声
    picked = [one["id"]] + [c["id"] for c in data["items"] if c["study_id"] == second][:2]
    body = {"studies": [study_id, second, third], "cards": picked, "format": "xlsx", "kind": "cards", "nickname": False}
    res = client.post("/api/merged/export", json=body)
    assert res.status_code == 200 and "合并3个研究" in unquote(res.headers["content-disposition"])
    sheet = load_workbook(io.BytesIO(res.content)).worksheets[0]
    rows = [list(r) for r in sheet.iter_rows(values_only=True)]
    assert rows[0] == main_headers(False) and len(rows) == 4
    table = [dict(zip(rows[0], r)) for r in rows[1:]]
    assert {r["研究编号"] for r in table} == {"R2S-1", "R2S-6"}
    assert next(r for r in table if r["标题"] == one["title"])["典型原声 1"]
    # 不在所选研究里的卡不会被带出去
    outside = [c["id"] for c in client.get("/api/merged/cards", params={"studies": str(third)}).json()["items"]]
    res = client.post("/api/merged/export", json={**body, "studies": [study_id], "cards": outside})
    assert res.status_code == 400
    assert client.post("/api/merged/export", json={**body, "studies": []}).status_code == 422
    assert client.post("/api/merged/export", json={**body, "format": "csv"}).status_code == 200
