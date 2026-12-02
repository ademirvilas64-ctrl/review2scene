"""FastAPI 应用：/api 下是接口，其余路径托管前端构建产物（单页应用）。"""

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app.api.cards import router as cards_router
from app.api.health import router as health_router
from app.api.marks import router as marks_router
from app.api.merged import router as merged_router
from app.api.reviews import router as reviews_router
from app.api.settings import router as settings_router
from app.api.status import router as status_router
from app.api.studies import router as studies_router
from app.api.themes import router as themes_router
from app.api.vehicles import router as vehicles_router
from app.api.xhs import router as xhs_router
from app.config import get_settings

logger = logging.getLogger(__name__)

app = FastAPI(title="场景找一找", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(health_router, prefix="/api")
app.include_router(settings_router, prefix="/api/settings")
app.include_router(status_router, prefix="/api/status")  # 运行状态（v4.16，原平台检测）
app.include_router(vehicles_router, prefix="/api/vehicles")
app.include_router(studies_router, prefix="/api/studies")
app.include_router(themes_router, prefix="/api/studies")  # 主题总览
app.include_router(cards_router, prefix="/api/cards")
app.include_router(reviews_router, prefix="/api/reviews")
app.include_router(marks_router, prefix="/api/marks")    # 卡片标记、入库候选
app.include_router(merged_router, prefix="/api/merged")  # 多研究合并查看
app.include_router(xhs_router, prefix="/api/xhs")        # 小红书账号与搜索设置

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    ),
}


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
async def api_not_found(rest: str) -> JSONResponse:
    return JSONResponse({"detail": "接口不存在"}, status_code=404)


def _dist() -> Path:
    return get_settings().web_dist


@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str) -> Response:
    dist = _dist().resolve()
    index = dist / "index.html"
    if not index.is_file():
        return JSONResponse({"detail": "前端尚未构建（web/dist 不存在）"}, status_code=503)
    if path:
        candidate = (dist / path).resolve()
        if candidate.is_relative_to(dist) and candidate.is_file():
            immutable = candidate.is_relative_to(dist / "assets")
            headers = {"Cache-Control": "public, max-age=31536000, immutable" if immutable else "no-cache"}
            return FileResponse(candidate, headers=headers)
        if Path(path).suffix:  # 带扩展名但不存在的静态文件：不回落到 index.html
            raise HTTPException(status_code=404)
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
