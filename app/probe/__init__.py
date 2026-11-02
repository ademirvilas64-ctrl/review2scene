"""M0 平台验证探针（PLAN §14 M0 的 7 项前提）。

全部接口都要求请求头 X-Probe-Token 与环境变量 PROBE_TOKEN 一致；未设置 PROBE_TOKEN 时整组接口不存在。
M0 结束后删除整个 app/probe 目录和 app/main.py 里的一行 include。
"""

import secrets
from urllib.parse import unquote

from fastapi import APIRouter, Depends, Header, HTTPException

from app.config import get_settings
from app.probe import autohome, jobs, llm, outbound, persist, runtime, xhs


def require_probe_token(x_probe_token: str | None = Header(default=None)) -> None:
    expected = get_settings().probe_token
    if not expected:
        raise HTTPException(status_code=404)
    given = unquote(x_probe_token or "")  # 前端按 URI 编码发送
    if not given or not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="探测令牌不正确")


router = APIRouter(dependencies=[Depends(require_probe_token)])
router.include_router(jobs.router)
router.include_router(llm.router)
router.include_router(autohome.router)
router.include_router(outbound.router)
router.include_router(persist.router)
router.include_router(runtime.router)
router.include_router(xhs.router)
