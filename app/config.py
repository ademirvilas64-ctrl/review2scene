"""运行配置：全部来自环境变量。

部署级密钥（数据库密码、探测令牌等）只放环境变量；模型地址和 Key 不在这里，
由管理员在网站设置页配置（PLAN §8.1，M1 实现）。
"""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _env(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


@dataclass(frozen=True)
class Settings:
    app_role: str
    port: int
    database_url: str | None
    probe_token: str | None
    admin_token: str | None
    web_dist: Path
    xhs_mcp_url: str | None
    xhs_mcp_token: str | None


@lru_cache
def get_settings() -> Settings:
    return Settings(
        app_role=(_env("APP_ROLE") or "web").lower(),
        port=int(_env("PORT") or "8000"),
        database_url=_env("DATABASE_URL"),
        probe_token=_env("PROBE_TOKEN"),
        admin_token=_env("ADMIN_TOKEN"),
        web_dist=Path(_env("WEB_DIST") or _REPO_ROOT / "web" / "dist"),
        xhs_mcp_url=(_env("XHS_MCP_URL") or "").rstrip("/") or None,
        xhs_mcp_token=_env("XHS_MCP_TOKEN"),
    )
