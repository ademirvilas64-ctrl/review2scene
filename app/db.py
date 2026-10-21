"""数据库连接。

M0 只需要按请求开连接；连接池、迁移工具在 M1 引入。
"""

import psycopg

from app.config import get_settings


class DatabaseNotConfigured(RuntimeError):
    pass


def _url() -> str:
    url = get_settings().database_url
    if not url:
        raise DatabaseNotConfigured("未设置 DATABASE_URL")
    return url


async def aconnect() -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(_url(), connect_timeout=5, autocommit=True)


def connect() -> psycopg.Connection:
    return psycopg.connect(_url(), connect_timeout=5, autocommit=True)
