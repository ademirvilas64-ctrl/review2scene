"""应用外壳：运行状态的权限、单页应用托管、健康检查。"""


def test_probe_is_gone(make_client):
    """平台检测并入设置的运行状态（v4.16），检测令牌取消。"""
    assert make_client().get("/api/probe/resources").status_code == 404


def test_status_is_public_without_database(make_client):
    resp = make_client().get("/api/status")
    body = resp.json()
    assert resp.status_code == 200 and body["db"] == "error"
    assert body["server"]["version"] == "4.18" and "uptime_s" in body["server"]


def test_status_check_requires_admin(make_client):
    assert make_client().post("/api/status/check").status_code == 503  # 没设 ADMIN_TOKEN
    client = make_client(ADMIN_TOKEN="tok")
    assert client.post("/api/status/check").status_code == 401
    assert client.post("/api/status/check", headers={"X-Admin-Token": "wrong"}).status_code == 401


def test_spa_fallback_and_static(make_client):
    client = make_client()
    assert client.get("/").status_code == 200
    deep = client.get("/studies/R2S-1/cards/R2S-05?tab=evidence")
    assert deep.status_code == 200 and "<title>r2s</title>" in deep.text
    asset = client.get("/assets/app-abc123.js")
    assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
    assert client.get("/assets/missing.js").status_code == 404
    assert client.get("/../pyproject.toml").status_code in (200, 404)  # 不会读到 dist 以外的文件
    assert "pyproject" not in client.get("/..%2Fpyproject.toml").text


def test_unknown_api_is_json_404(make_client):
    client = make_client()
    resp = client.get("/api/nope")
    assert resp.status_code == 404 and resp.json()["detail"]


def test_health_without_database(make_client):
    body = make_client().get("/api/health").json()
    assert body["status"] == "ok" and body["db"] == "not_configured"


def test_security_headers(make_client):
    resp = make_client().get("/")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
