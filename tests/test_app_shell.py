"""应用外壳：探测接口的令牌保护、单页应用托管、健康检查。"""


def test_probe_disabled_without_token_env(make_client):
    client = make_client()
    assert client.get("/api/probe/resources").status_code == 404


def test_probe_requires_matching_token(make_client):
    client = make_client(PROBE_TOKEN="s3cret-token")
    assert client.get("/api/probe/resources").status_code == 401
    assert client.get("/api/probe/resources", headers={"X-Probe-Token": "wrong"}).status_code == 401
    resp = client.get("/api/probe/resources", headers={"X-Probe-Token": "s3cret-token"})
    assert resp.status_code == 200
    assert "PROBE_TOKEN" in resp.json()["env_names"]
    assert "s3cret-token" not in resp.text


def test_job_list_requires_token(make_client):
    client = make_client(PROBE_TOKEN="tok")
    assert client.get("/api/probe/jobs").status_code == 401
    resp = client.get("/api/probe/jobs", headers={"X-Probe-Token": "tok"})
    assert resp.status_code == 200 and isinstance(resp.json(), list)


def test_request_info_hides_secrets(make_client):
    client = make_client(PROBE_TOKEN="tok")
    resp = client.get(
        "/api/probe/request",
        headers={"X-Probe-Token": "tok", "Cookie": "sid=abc; theme=dark", "X-Forwarded-User": "zhang"},
    )
    body = resp.json()
    headers = {h["name"]: h for h in body["headers"]}
    assert "abc" not in resp.text and "tok" not in headers["x-probe-token"]["value"]
    assert headers["x-forwarded-user"]["value"] == "zhang" and headers["x-forwarded-user"]["identity_hint"]
    assert body["cookie_names"] == ["sid", "theme"]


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
