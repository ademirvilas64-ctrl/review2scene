"""⑦ 小红书：调用容器里的 xiaohongshu-mcp，验证能出二维码、扫码后能登录。

只开放 4 个调用：健康检查、取登录二维码、查登录状态、清除登录态（PLAN §5.2 ④ 的只读白名单子集）。
不搜索、不读笔记，更不发布、评论、点赞。
"""

from typing import Any

import httpx
from fastapi import APIRouter, HTTPException

from app.config import get_settings

router = APIRouter()


def _base() -> tuple[str, dict[str, str]]:
    settings = get_settings()
    if not settings.xhs_mcp_url:
        raise HTTPException(status_code=503, detail="未配置 XHS_MCP_URL（小红书组件还没部署）")
    headers = {"Authorization": f"Bearer {settings.xhs_mcp_token}"} if settings.xhs_mcp_token else {}
    return settings.xhs_mcp_url, headers


async def _call(method: str, path: str, timeout: float) -> dict[str, Any]:
    base, headers = _base()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0)) as client:
            resp = await client.request(method, f"{base}{path}", headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"连不上小红书组件：{type(exc).__name__}: {exc}"[:300]) from exc
    try:
        body = resp.json()
    except ValueError:
        body = {"raw": resp.text[:300]}
    if resp.status_code != 200 or body.get("success") is False:
        raise HTTPException(status_code=502, detail=f"小红书组件返回 {resp.status_code}：{str(body)[:300]}")
    return body


@router.get("/xhs/health")
async def xhs_health() -> dict:
    return await _call("GET", "/health", 10)


@router.post("/xhs/qrcode")
async def xhs_qrcode() -> dict:
    data = (await _call("GET", "/api/v1/login/qrcode", 90)).get("data") or {}
    img = data.get("img") or ""
    if img and not img.startswith("data:image/"):
        img = f"data:image/png;base64,{img}"
    if len(img) > 2_000_000:
        raise HTTPException(status_code=502, detail="二维码图片异常（过大）")
    return {"is_logged_in": bool(data.get("is_logged_in")), "timeout": data.get("timeout"), "img": img or None}


@router.get("/xhs/status")
async def xhs_status() -> dict:
    data = (await _call("GET", "/api/v1/login/status", 60)).get("data") or {}
    return {"is_logged_in": bool(data.get("is_logged_in")), "username": data.get("username")}


@router.post("/xhs/logout")
async def xhs_logout() -> dict:
    return (await _call("DELETE", "/api/v1/login/cookies", 30)).get("data") or {}
