"""数据库迁移管理：按序号执行、幂等、出错时回滚。

用法：
    uv run python -m app.migrations          # 应用所有未执行的迁移
    uv run python -m app.migrations --list   # 只列出状态，不执行
"""

from __future__ import annotations

import argparse
import importlib
import logging
import pkgutil
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg

from app.db import connect

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent

CREATE_LOG = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def applied(conn: psycopg.Connection) -> set[str]:
    conn.execute(CREATE_LOG)
    cur = conn.execute("SELECT version FROM schema_migrations")
    return {row[0] for row in cur.fetchall()}


def migration_modules() -> list[str]:
    """Return migration module names sorted by version prefix."""
    names = [
        name
        for _, name, _ in pkgutil.iter_modules([str(MIGRATIONS_DIR)])
        if name[0].isdigit()
    ]
    return sorted(names)


def run(only_list: bool = False) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with connect() as conn:
        # Advisory lock prevents two processes (web + worker) from racing on startup.
        # The second one will wait, find nothing pending, and return immediately.
        conn.execute("SELECT pg_advisory_lock(20261021)")
        done = applied(conn)
        pending = [m for m in migration_modules() if m not in done]
        if not pending:
            logger.info("所有迁移已执行，无需操作。")
            return
        logger.info("待执行：%s", pending)
        if only_list:
            return
        for name in pending:
            mod = importlib.import_module(f"app.migrations.{name}")
            logger.info("执行 %s …", name)
            try:
                with conn.transaction():
                    mod.upgrade(conn)  # type: ignore[attr-defined]
                    conn.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s)", (name,)
                    )
            except Exception:
                logger.exception("迁移 %s 失败，已回滚", name)
                raise
            logger.info("完成 %s", name)
        # Lock releases automatically when the connection closes.


def __main__() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    run(only_list=args.list)


if __name__ == "__main__":
    __main__()
