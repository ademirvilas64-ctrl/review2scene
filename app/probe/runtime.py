"""⑤ 访问范围与用户身份：看网关转给应用的请求头里有没有登录用户的信息。
⑥ 资源配额：读容器的内存 / CPU 上限、磁盘、/dev/shm、CPU 架构。
"""

import os
import platform
import shutil
import socket
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Request

from app.config import get_settings

router = APIRouter()

_HIDDEN = {"cookie", "authorization", "proxy-authorization", "x-probe-token"}
_HIDDEN_PARTS = ("token", "secret", "password", "passwd", "session", "signature", "apikey", "api-key")
_IDENTITY_HINTS = ("user", "email", "mail", "name", "employee", "staff", "openid", "open-id", "unionid",
                   "union-id", "uid", "feilian", "sso", "identity", "account", "mdou", "auth-request", "remote")
_NOT_IDENTITY = {"user-agent"}


def describe_headers(headers: list[tuple[str, str]]) -> list[dict[str, Any]]:
    rows = []
    for raw_name, value in headers:
        name = raw_name.lower()
        hidden = name in _HIDDEN or any(p in name for p in _HIDDEN_PARTS)
        rows.append({
            "name": name,
            "value": f"（已隐藏，{len(value)} 字符）" if hidden else value[:200],
            "identity_hint": name not in _NOT_IDENTITY and any(h in name for h in _IDENTITY_HINTS),
        })
    return rows


def cookie_names(cookie_header: str | None) -> list[str]:
    if not cookie_header:
        return []
    return sorted({part.split("=", 1)[0].strip() for part in cookie_header.split(";") if "=" in part})


@router.get("/request")
async def request_info(request: Request) -> dict:
    return {
        "client_ip": request.client.host if request.client else None,
        "scheme": request.url.scheme,
        "host": request.headers.get("host"),
        "path": request.url.path,
        "headers": describe_headers(request.headers.items()),
        "cookie_names": cookie_names(request.headers.get("cookie")),
    }


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def _bytes(value: str | None) -> int | None:
    if value is None or not value.isdigit():
        return None
    number = int(value)
    return None if number >= 2**60 else number  # cgroup v1 的“无上限”是一个极大值


def _mib(value: int | None) -> float | None:
    return round(value / 2**20, 1) if value is not None else None


def cgroup_limits() -> dict[str, Any]:
    if Path("/sys/fs/cgroup/cgroup.controllers").exists():  # cgroup v2
        cpu_max = (_read("/sys/fs/cgroup/cpu.max") or "max").split()
        cpus = None if cpu_max[0] == "max" else round(int(cpu_max[0]) / int(cpu_max[1]), 2)
        mem_max = _read("/sys/fs/cgroup/memory.max")
        return {"cgroup": "v2", "cpu_limit": cpus,
                "memory_limit_mib": _mib(None if mem_max == "max" else _bytes(mem_max)),
                "memory_current_mib": _mib(_bytes(_read("/sys/fs/cgroup/memory.current")))}
    quota = _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us")
    period = _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us")
    cpus = round(int(quota) / int(period), 2) if quota and period and quota.lstrip("-").isdigit() and int(quota) > 0 else None
    return {"cgroup": "v1" if quota is not None else "unknown", "cpu_limit": cpus,
            "memory_limit_mib": _mib(_bytes(_read("/sys/fs/cgroup/memory/memory.limit_in_bytes"))),
            "memory_current_mib": _mib(_bytes(_read("/sys/fs/cgroup/memory/memory.usage_in_bytes")))}


def _disk(path: str) -> dict[str, Any] | None:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return {"path": path, "total_mib": _mib(usage.total), "free_mib": _mib(usage.free)}


def _resolve(host: str | None) -> dict[str, Any] | None:
    if not host:
        return None
    try:
        return {"host": host, "addresses": sorted({ai[4][0] for ai in socket.getaddrinfo(host, None)})}
    except OSError as exc:
        return {"host": host, "error": f"{type(exc).__name__}: {exc}"}


@router.get("/resources")
async def resources() -> dict:
    meminfo = _read("/proc/meminfo") or ""
    mem_total_kib = next((int(line.split()[1]) for line in meminfo.splitlines() if line.startswith("MemTotal:")), None)
    db_host = urlparse(get_settings().database_url or "").hostname
    return {
        "hostname": socket.gethostname(),
        "machine": platform.machine(),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "uid": os.getuid(),
        "cpu_count_visible": os.cpu_count(),
        **cgroup_limits(),
        "node_memory_mib": round(mem_total_kib / 1024, 1) if mem_total_kib else None,
        "disks": [d for d in (_disk("/"), _disk("/tmp"), _disk("/dev/shm")) if d],
        "db_host": _resolve(db_host),
        "env_names": sorted(os.environ.keys()),
    }
