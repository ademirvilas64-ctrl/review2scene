"""设置页（要 Postgres，同 test_pipeline_db.py 的 TEST_DATABASE_URL）：口令、模型服务、模型、角色、测试连接。

管理员第一次配模型就是走这条路，任何一步报错都会卡住整个平台。
"""

from __future__ import annotations

import json
import os

from urllib.parse import quote

import httpx
import psycopg
import pytest

TEST_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not TEST_URL or "test" not in TEST_URL.rsplit("/", 1)[-1], reason="需要 TEST_DATABASE_URL（库名含 test）",
)

ADMIN = "admin-口令-123"
KEY = "sk-test-0123456789abcd"
H = {"X-Admin-Token": quote(ADMIN)}
REAL_ASYNC_CLIENT = httpx.AsyncClient  # 前端按 URI 编码发送


@pytest.fixture
def client(make_client):
    from app.llm.crypto import generate_key

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    c = make_client(DATABASE_URL=TEST_URL, ADMIN_TOKEN=ADMIN, MODEL_SECRET_KEY=generate_key())
    from app.migrations import run as migrate

    migrate()
    return c


def _gateway(monkeypatch, handler):
    """把设置页发出去的模型请求接到假网关上。"""
    import app.api.settings as settings_api

    monkeypatch.setattr(settings_api.httpx, "AsyncClient",
                        lambda **kw: REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kw))


def _setup_model(client, **model) -> int:
    sid = client.post("/api/settings/services", headers=H,
                      json={"name": "llm-center", "base_url": "https://llm.example.com/v1", "api_key": KEY}).json()["id"]
    body = {"service_id": sid, "model_name": "flash-mb", "json_mode": True,
            "thinking_off": {"thinking": {"type": "disabled"}}, "thinking_on": {"thinking": {"type": "enabled"}}}
    r = client.post("/api/settings/models", headers=H, json={**body, **model})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_admin_check(client):
    assert client.get("/api/settings/check").status_code == 401
    assert client.get("/api/settings/check", headers={"X-Admin-Token": quote("错的")}).status_code == 401
    assert client.get("/api/settings/check", headers=H).json() == {"ok": True}


def test_full_setup_flow_never_leaks_key(client):
    mid = _setup_model(client)
    services = client.get("/api/settings/services")
    assert services.json()[0]["api_key_tail"] == "…abcd"
    models = client.get("/api/settings/models").json()
    assert models[0]["thinking_off"] == {"thinking": {"type": "disabled"}}

    # 改模型：关掉 JSON 模式、换关闭思考的写法
    r = client.patch(f"/api/settings/models/{mid}", headers=H,
                     json={"json_mode": False, "thinking_off": {"enable_thinking": False}})
    assert r.status_code == 200, r.text
    m = client.get("/api/settings/models").json()[0]
    assert m["json_mode"] is False and m["thinking_off"] == {"enable_thinking": False}

    for role, thinking in [("extract", False), ("write_card", True)]:
        r = client.put(f"/api/settings/roles/{role}", headers=H,
                       json={"primary_model": mid, "fallback_model": None, "thinking": thinking,
                             "max_tokens": 8192, "temperature": 0.3})
        assert r.status_code == 200, r.text
    roles = {r["role"]: r for r in client.get("/api/settings/roles").json()}
    assert roles["write_card"]["thinking"] is True and roles["write_card"]["temperature"] == 0.3
    assert roles["classify"]["primary_model"] is None

    # 换 Key：留空表示不换
    sid = services.json()[0]["id"]
    client.patch(f"/api/settings/services/{sid}", headers=H, json={"name": "改名", "api_key": ""})
    assert client.get("/api/settings/services").json()[0]["api_key_tail"] == "…abcd"
    client.patch(f"/api/settings/services/{sid}", headers=H, json={"api_key": "sk-new-9999"})
    assert client.get("/api/settings/services").json()[0]["api_key_tail"] == "…9999"

    # 停用再启用
    client.patch(f"/api/settings/models/{mid}", headers=H, json={"is_active": False})
    assert client.get("/api/settings/models").json()[0]["is_active"] is False
    client.patch(f"/api/settings/models/{mid}", headers=H, json={"is_active": True})
    assert client.get("/api/settings/models").json()[0]["is_active"] is True

    for path in ("services", "models", "roles", "params"):
        assert KEY not in client.get(f"/api/settings/{path}").text
        assert "sk-new-9999" not in client.get(f"/api/settings/{path}").text


def test_write_requires_admin(client):
    r = client.post("/api/settings/services", json={"name": "x", "base_url": "https://x", "api_key": "k"})
    assert r.status_code == 401
    r = client.post("/api/settings/models/1/test")
    assert r.status_code == 401


def test_connection_test_reports_each_check(client, monkeypatch):
    mid = _setup_model(client)
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://llm.example.com/v1/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {KEY}"
        body = json.loads(request.content)
        seen.append(body)
        if body["thinking"]["type"] == "disabled":
            assert body["response_format"] == {"type": "json_object"}
            msg = {"content": '{"ok": true, "n": 3}'}
        else:
            msg = {"content": "135", "reasoning_content": "15=3×5，27=3³……"}
        return httpx.Response(200, json={"choices": [{"message": msg, "finish_reason": "stop"}]})

    _gateway(monkeypatch, handler)
    r = client.post(f"/api/settings/models/{mid}/test", headers=H)
    assert r.status_code == 200, r.text
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert [c["pass"] for c in checks.values()] == [True, True, True, True], checks
    assert len(seen) == 2


def test_connection_test_explains_failures(client, monkeypatch):
    mid = _setup_model(client)

    def bad_key(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": f"invalid api key {KEY}"})

    _gateway(monkeypatch, bad_key)
    r = client.post(f"/api/settings/models/{mid}/test", headers=H).json()
    assert r["checks"][0]["pass"] is False and "Key 不正确" in r["checks"][0]["note"]
    assert KEY not in json.dumps(r, ensure_ascii=False)

    def thinking_ignored(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "好的：{\"ok\": true}", "reasoning_content": "想一想"}}]})

    _gateway(monkeypatch, thinking_ignored)
    checks = {c["name"]: c for c in client.post(f"/api/settings/models/{mid}/test", headers=H).json()["checks"]}
    assert checks["连通"]["pass"] and not checks["关闭思考"]["pass"] and not checks["JSON 输出"]["pass"]

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    _gateway(monkeypatch, down)
    r = client.post(f"/api/settings/models/{mid}/test", headers=H).json()
    assert r["checks"][0]["pass"] is False and "连不上" in r["checks"][0]["note"]


def test_xiaohongshu_account_words_and_new_study(client):
    """小红书（v4.13）：账号状态公开可读；改搜索词要口令；没绑定不能勾小红书；勾了每款车每个词建一个搜索词
    （v4.15 起是车主自己会写的 9 个词，不再只搜车型名）。"""
    mid = _setup_model(client)
    assert client.put("/api/settings/roles/extract", headers=H, json={"primary_model": mid}).status_code == 200

    account = client.get("/api/xhs/account").json()
    assert account["state"] == "unbound" and account["state_label"] == "未绑定"
    assert len(account["scene_words"]) == 9 and account["remaining"] == account["daily_cap"] == 300
    assert "接客户" in account["scene_words"]
    assert client.put("/api/xhs/words", json={"words": ["家庭长途"]}).status_code == 401
    r = client.put("/api/xhs/words", headers=H, json={"words": [" 家庭长途 ", "工作", "工作", ""]})
    assert r.status_code == 200 and r.json()["scene_words"] == ["家庭长途", "工作"]
    assert client.put("/api/xhs/words", headers=H, json={"words": ["很" * 21]}).status_code == 400
    assert client.post("/api/xhs/account/qrcode").status_code == 401
    # 组件没部署：报 503 和原因，账号状态不动
    r = client.post("/api/xhs/account/check", headers=H)
    assert r.status_code == 503 and "还没部署" in r.json()["detail"]
    assert client.get("/api/xhs/account").json()["state"] == "unbound"

    body = {"series_ids": [7], "autohome_ids": [7], "names": ["ES8"], "brands": ["蔚来"],
            "sources": ["autohome", "xiaohongshu"]}
    r = client.post("/api/studies", json=body)
    assert r.status_code == 409 and "未绑定" in r.json()["detail"]
    assert client.post("/api/studies", json={**body, "sources": ["weibo"]}).status_code == 400

    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("UPDATE xhs_account SET state='ok'")
    study_id = client.post("/api/studies", json=body).json()["id"]
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        queries = conn.execute("SELECT seq, word, query FROM xhs_queries WHERE study_id=%s ORDER BY seq",
                               (study_id,)).fetchall()
        tasks = conn.execute("SELECT task_type, count(*) FROM tasks WHERE study_id=%s GROUP BY 1 ORDER BY 1",
                             (study_id,)).fetchall()
        names = conn.execute("SELECT xhs_search_names FROM studies WHERE id=%s", (study_id,)).fetchone()[0]
    assert queries == [(1, "家庭长途", "蔚来ES8 家庭长途"), (2, "工作", "蔚来ES8 工作")]
    assert tasks == [("fetch_list", 1), ("xhs_search", 2)] and names == {"7": "蔚来ES8"}
    progress = client.get(f"/api/studies/{study_id}/progress").json()
    assert progress["xhs"]["searched"] == 0 and len(progress["xhs"]["queries"]) == 2
    # v4.15 起新发起的研究出座舱 idea
    assert progress["pipeline"] == "ideas"
    assert client.get(f"/api/xhs/studies/{study_id}/notes").json()["items"] == []

    # 改了搜索用的车型名
    r = client.post("/api/studies", json={**body, "xhs_names": ["  ES8 新款 "]})
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        first = conn.execute("SELECT query FROM xhs_queries WHERE study_id=%s AND seq=1", (r.json()["id"],)).fetchone()
    assert first == ("ES8 新款 家庭长途",)


def test_status_and_study_library(client, monkeypatch):
    """运行状态（v4.16）：公开可读、不含 Key；测试连接的结果记下来。研究库：研究用途、走到哪一步、按用途搜。"""
    mid = _setup_model(client)
    assert client.put("/api/settings/roles/extract", headers=H, json={"primary_model": mid}).status_code == 200

    status = client.get("/api/status").json()
    assert status["db"] == "ok" and status["tasks"] == {"studies": 0, "running": 0, "queued": 0}
    assert [m["name"] for m in status["models"]["items"]] == ["flash-mb"]
    assert status["models"]["items"][0]["check"] is None and status["models"]["paused"] is False
    assert status["xiaohongshu"]["state"] == "unbound" and KEY not in json.dumps(status, ensure_ascii=False)

    def ok(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        msg = ({"content": '{"ok": true}'} if body["thinking"]["type"] == "disabled"
               else {"content": "135", "reasoning_content": "想一想"})
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    _gateway(monkeypatch, ok)
    assert client.post(f"/api/settings/models/{mid}/test", headers=H).status_code == 200
    check = client.get("/api/status").json()["models"]["items"][0]["check"]
    assert check["ok"] is True and "耗时" in check["note"]

    body = {"series_ids": [7], "autohome_ids": [7], "names": ["ES8"], "brands": ["蔚来"],
            "purpose": "  比亚迪   商务场景输入 "}
    study_id = client.post("/api/studies", json=body).json()["id"]
    [row] = client.get("/api/studies").json()
    assert row["id"] == study_id and row["purpose"] == "比亚迪 商务场景输入" and row["pipeline"] == "ideas"
    assert row["stage"] == {"label": "抓取口碑", "done": 0, "total": 1}
    assert row["reviews"] == {"autohome": 0, "xiaohongshu": 0} and row["top"] is None and row["marked"] == 0
    assert [d["domain"] for d in row["domains"]] == ["工作", "家庭", "个人", "通用"]
    assert client.get("/api/studies/search", params={"q": "商务场景"}).json()["ids"] == [study_id]
    assert client.get(f"/api/studies/{study_id}/progress").json()["purpose"] == "比亚迪 商务场景输入"
    assert client.get("/api/status").json()["tasks"] == {"studies": 1, "running": 0, "queued": 1}
    assert client.post("/api/studies", json={**body, "purpose": "很" * 81}).status_code == 422
