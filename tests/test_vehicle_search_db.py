"""车型搜索接口（要 Postgres，同 test_pipeline_db.py 的 TEST_DATABASE_URL）：车型库第一次搜索时自动取、
口碑数一周内不重查、研究过的车排前面、车型库取不到时退回汽车之家搜索、研究记录搜索。汽车之家全部用假的。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import psycopg
import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not TEST_URL or "test" not in TEST_URL.rsplit("/", 1)[-1], reason="需要 TEST_DATABASE_URL（库名含 test）",
)

FIXTURE = Path(__file__).parent / "fixtures" / "autohome_catalog.json"
CATALOG = [
    {"seriesid": sid, "brand": brand, "brand_id": None, "factory": factory, "name": name, "on_sale": on_sale}
    for sid, brand, factory, name, on_sale in json.loads(FIXTURE.read_text(encoding="utf-8"))
]


class FakeAutohome:
    """替身：记下调了几次。"""

    catalog_calls = 0
    count_calls = 0
    search_calls = 0
    blocked = False

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def fetch_catalog(self):
        from app.sources.autohome import AutohomeBlocked

        type(self).catalog_calls += 1
        if type(self).blocked:
            raise AutohomeBlocked("HTTP 403")
        return CATALOG

    async def series_review_count(self, series_id):
        type(self).count_calls += 1
        return 2263

    async def search_series(self, q):
        type(self).search_calls += 1
        return [{"seriesid": 99999, "seriesname": "新车X1", "brand": "新品牌"}] if "新车" in q else []


@pytest.fixture
def client(make_client, monkeypatch):
    import app.api.vehicles as vehicles_api
    import app.vehicle_catalog as catalog

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    c = make_client(DATABASE_URL=TEST_URL)
    from app.migrations import run as migrate

    migrate()
    for name in ("catalog_calls", "count_calls", "search_calls"):
        setattr(FakeAutohome, name, 0)
    FakeAutohome.blocked = False
    monkeypatch.setattr(catalog, "AutohomeClient", FakeAutohome)
    monkeypatch.setattr(vehicles_api, "AutohomeClient", FakeAutohome)
    monkeypatch.setattr(vehicles_api, "COUNT_INTERVAL_S", 0)
    monkeypatch.setattr(catalog, "_index", None)
    monkeypatch.setattr(catalog, "_index_version", None)
    monkeypatch.setattr(catalog, "_failed_at", -10_000.0)
    return c


def test_catalog_fetched_on_first_search_then_reused(client):
    r = client.get("/api/vehicles/search", params={"q": "问界"}).json()
    assert r["source"] == "catalog" and r["catalog_size"] == len(CATALOG) and r["total"] == 5
    assert {x["seriesname"] for x in r["items"]} == {"问界M5", "问界M6", "问界M7", "问界M8", "问界M9"}
    assert all(x["match"] == "brand" and x["on_sale"] for x in r["items"])
    assert FakeAutohome.catalog_calls == 1

    gust = client.get("/api/vehicles/search", params={"q": "古斯特"}).json()["items"][0]
    assert gust["seriesname"] == "古思特" and gust["reason"] == "按读音匹配"
    assert FakeAutohome.catalog_calls == 1 and FakeAutohome.search_calls == 0


def test_review_count_cached_for_a_week_and_studied_first(client):
    first = client.get("/api/vehicles/search", params={"q": "M9"}).json()["items"]
    m9 = next(x for x in first if x["seriesname"] == "问界M9")
    assert m9["review_count"] is None and not m9["count_fresh"]

    assert client.post("/api/vehicles/7207/review-count").json()["review_count"] == 2263
    assert client.post("/api/vehicles/7207/review-count").json()["review_count"] == 2263
    assert FakeAutohome.count_calls == 1  # 一周内不重查
    m9 = next(x for x in client.get("/api/vehicles/search", params={"q": "M9"}).json()["items"]
              if x["seriesname"] == "问界M9")
    assert m9["review_count"] == 2263 and m9["count_fresh"]

    # 研究过的车（研究库里有它的研究）：排在同档前面，口碑数用抓取时记下的
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO series (id, autohome_id, name, brand, review_count) VALUES (4427, 4427, '蔚来ES8', '蔚来', 2300)")
        conn.execute("INSERT INTO series (id, autohome_id, name, brand, review_count) VALUES (8184, 8184, '比亚迪M9', '比亚迪', 120)")
        study = conn.execute("INSERT INTO studies (short_id, series_ids) VALUES ('R2S-1', '{8184, 4427}') RETURNING id").fetchone()[0]
    items = client.get("/api/vehicles/search", params={"q": "M9"}).json()["items"]
    assert items[0]["seriesname"] == "比亚迪M9" and items[0]["studied"] and items[0]["review_count"] == 120
    # 研究删掉了就不算研究过（v4.18），口碑数照样记着
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE studies SET deleted_at = now() WHERE id = %s", (study,))
    byd = next(x for x in client.get("/api/vehicles/search", params={"q": "M9"}).json()["items"] if x["seriesname"] == "比亚迪M9")
    assert not byd["studied"] and byd["review_count"] == 120
    assert client.post("/api/vehicles/4427/review-count").json()["review_count"] == 2300
    assert FakeAutohome.count_calls == 1


def test_no_hit_falls_back_and_suggests(client):
    r = client.get("/api/vehicles/search", params={"q": "坦克301"}).json()
    assert r["items"] == [] and r["source"] == "autohome" and FakeAutohome.search_calls >= 1
    assert "坦克300" in [x["seriesname"] for x in r["suggestions"]]

    r = client.get("/api/vehicles/search", params={"q": "新车X1"}).json()
    assert [x["seriesname"] for x in r["items"]] == ["新车X1"] and r["items"][0]["match"] == "autohome"
    assert r["suggestions"] == []


def test_blocked_catalog_falls_back_without_retrying(client):
    FakeAutohome.blocked = True
    r = client.get("/api/vehicles/search", params={"q": "新车"}).json()
    assert r["catalog_size"] == 0 and r["source"] == "autohome" and r["items"][0]["seriesname"] == "新车X1"
    client.get("/api/vehicles/search", params={"q": "新车"})
    assert FakeAutohome.catalog_calls == 1  # 10 分钟内不再试


def test_study_search(client):
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO series (id, autohome_id, name, brand) VALUES (4427, 4427, '蔚来ES8', '蔚来'), "
                     "(7207, 7207, '问界M9', 'AITO 问界')")
        for short, sids, who in [("R2S-1", [4427], "张三"), ("R2S-2", [7207], None), ("R2S-3", [4427, 7207], "李四")]:
            conn.execute(
                "INSERT INTO studies (short_id, initiator, series_ids, sources, model_snapshot, params_snapshot) "
                "VALUES (%s, %s, %s, '{autohome}', '{}', '{}')",
                (short, who, sids),
            )
    ids = lambda q: client.get("/api/studies/search", params={"q": q}).json()["ids"]  # noqa: E731
    by_short = {r["short_id"]: r["id"] for r in client.get("/api/studies").json()}
    assert sorted(ids("问界")) == sorted([by_short["R2S-2"], by_short["R2S-3"]])
    assert ids("wenjie") == ids("问界")
    assert ids("R2S-1") == [by_short["R2S-1"]]
    assert ids("张三") == [by_short["R2S-1"]]
