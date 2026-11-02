"""统一入口：`python -m app`，按环境变量 APP_ROLE 启动 web（默认）或 worker。

启动时自动运行数据库迁移（幂等，已执行的不重复跑）。
web+api 与 worker 共用一个镜像，M豆 上不同组件只需设置不同的 APP_ROLE。
"""

import logging
import sys
import time

import psycopg

from app.config import get_settings

logger = logging.getLogger(__name__)

DB_WAIT_S = 180  # 数据库滚动更新时要等旧实例退出、新实例启动


def _wait_for_db(timeout_s: float = DB_WAIT_S, interval_s: float = 3.0) -> None:
    """数据库还没准备好时先等，不直接退出：部署时各组件同时启动，退出会被平台判成崩溃。"""
    from app.db import connect

    deadline = time.monotonic() + timeout_s
    while True:
        try:
            with connect():
                return
        except psycopg.OperationalError as exc:
            if time.monotonic() >= deadline:
                raise
            logger.info("等待数据库就绪：%s", next(iter(str(exc).splitlines()), type(exc).__name__))
            time.sleep(interval_s)


def _migrate() -> None:
    """应用启动前跑迁移；数据库未配置时跳过（本地开发无 DB 时不报错）。"""
    settings = get_settings()
    if not settings.database_url:
        return
    try:
        _wait_for_db()
        from app.migrations import run
        run()
    except Exception as exc:
        # 迁移失败属于致命错误，打印后退出
        logger.critical("数据库迁移失败，服务终止：%s", exc)
        sys.exit(1)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _migrate()
    settings = get_settings()
    if settings.app_role == "worker":
        from app.worker.main import run
        run()
    elif settings.app_role == "web":
        import uvicorn
        uvicorn.run(
            "app.main:app",
            host="0.0.0.0",
            port=settings.port,
            proxy_headers=True,
            forwarded_allow_ips="*",
            access_log=False,
        )
    else:
        sys.exit(f"未知的 APP_ROLE：{settings.app_role}（应为 web 或 worker）")


if __name__ == "__main__":
    main()
