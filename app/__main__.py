"""统一入口：`python -m app`，按环境变量 APP_ROLE 启动 web（默认）或 worker。

web+api 与 worker 共用一个镜像，M豆 上不同组件只需设置不同的 APP_ROLE。
"""

import logging
import sys

from app.config import get_settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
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
