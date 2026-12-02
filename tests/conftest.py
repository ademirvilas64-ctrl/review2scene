import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


@pytest.fixture
def make_client(monkeypatch, tmp_path):
    """按给定环境变量构造应用客户端；web/dist 指向临时目录，不依赖真实前端构建。"""

    def factory(**env: str) -> TestClient:
        dist = tmp_path / "dist"
        (dist / "assets").mkdir(parents=True, exist_ok=True)
        (dist / "index.html").write_text("<!doctype html><title>r2s</title>", encoding="utf-8")
        (dist / "assets" / "app-abc123.js").write_text("console.log(1)", encoding="utf-8")
        monkeypatch.setenv("WEB_DIST", str(dist))
        for name in ("ADMIN_TOKEN", "DATABASE_URL", "XHS_MCP_URL", "XHS_MCP_TOKEN"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        from app.main import app

        return TestClient(app)

    yield factory
    get_settings.cache_clear()
