"""健康检查：给 mdou2 / 负载均衡探活用，不返回任何敏感信息。"""

import time

from fastapi import APIRouter

from app import __version__
from app.db import DatabaseNotConfigured, aconnect

router = APIRouter()
STARTED = time.time()


@router.get("/health")
async def health() -> dict:
    db = "ok"
    try:
        async with await aconnect() as conn:
            await conn.execute("SELECT 1")
    except DatabaseNotConfigured:
        db = "not_configured"
    except Exception:
        db = "error"
    return {"status": "ok", "version": __version__, "uptime_s": round(time.time() - STARTED), "db": db}
