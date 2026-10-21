"""统一入口：`python -m app`，按环境变量 APP_ROLE 启动 web（默认）或 worker。

启动时自动运行数据库迁移（幂等，已执行的不重复跑）。
web+api 与 worker 共用一个镜像，M豆 上不同组件只需设置不同的 APP_ROLE。
"""

import logging
import sys

from app.config import get_settings


def _migrate() -> None:
    """应用启动前跑迁移；数据库未配置时跳过（本地开发无 DB 时不报错）。"""
    settings = get_settings()
    if not settings.database_url:
        return
    try:
        from app.migrations import run
        run()
    except Exception as exc:
        # 迁移失败属于致命错误，打印后退出
        logging.getLogger(__name__).critical("数据库迁移失败，服务终止：%s", exc)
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
