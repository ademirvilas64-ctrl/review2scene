"""M豆 部署助手（源码上传模式：打包源码 → M豆 云端按 Dockerfile 构建 → 部署到组件）。

凭据：环境变量 MDOU_API_KEY；没有时读 M豆 部署技能写入的 ~/.cursor/skills/mdou-deploy/.credentials.json。
本脚本从不打印 Key，也不打印环境变量的值。

在仓库根目录运行（应用 ID 默认取环境变量 MDOU_APP_ID，否则用 M0 的开发环境应用 279）：
  uv run python deploy/mdou.py stage --out /tmp/r2s-ctx         # 只生成构建上下文目录（本地 docker build 用）
  uv run python deploy/mdou.py package                          # 打包并列出包内文件，不上传
  uv run python deploy/mdou.py status | components | detail -c 276
  uv run python deploy/mdou.py deploy -c 276                    # 上传构建并部署，轮询到结束
  uv run python deploy/mdou.py create --name r2s-db --alias 数据库 --image <镜像> --port 5432 --memory 1024
  uv run python deploy/mdou.py envs -c 276                      # 只列变量名
  uv run python deploy/mdou.py set-envs -c 276 --file .env.mdou.web
  uv run python deploy/mdou.py port -c 276 --port 8000 | domain -c 276 --port 8000
  uv run python deploy/mdou.py operate -c 276 --action upgrade|start|stop
  uv run python deploy/mdou.py logs [--minutes 15]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APP_ID = 279
CRED_FILE = Path.home() / ".cursor" / "skills" / "mdou-deploy" / ".credentials.json"
STATE_FILE = Path.home() / ".cache" / "review2scene" / "mdou-last-deploy.json"
REDEPLOY_GAP_S = 300  # M豆 文档：5 分钟内不要对同一应用重复触发构建，否则会被 Rainbond 限频
# 构建上下文只放镜像需要的文件；git 忽略的文件（.env、legacy、node_modules、dist…）一律不进包
CONTEXT_PATHS = ["app", "web", "requirements.txt"]
MAX_PACKAGE_MB = 200


def credentials() -> tuple[str, str]:
    key = os.environ.get("MDOU_API_KEY", "").strip()
    base = os.environ.get("MDOU_API_BASE", "").strip()
    if not key and CRED_FILE.exists():
        data = json.loads(CRED_FILE.read_text(encoding="utf-8"))
        key = (data.get("apiKey") or "").strip()
        base = base or (data.get("apiBase") or "").strip()
    if not key:
        sys.exit("缺少 M豆 API Key：设置 MDOU_API_KEY，或先安装 M豆 部署技能")
    return (base or "https://mdou.modelbest.co/api/mdou").rstrip("/"), key


class Mdou:
    def __init__(self, app_id: int) -> None:
        self.base, key = credentials()
        self.app_id = app_id
        self.client = httpx.Client(timeout=httpx.Timeout(120.0, connect=15.0), headers={"X-API-Key": key})

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        resp = self.client.request(method, f"{self.base}{path}", **kwargs)
        try:
            body = resp.json()
        except ValueError:
            sys.exit(f"M豆 返回非 JSON（HTTP {resp.status_code}）：{resp.text[:300]}")
        if resp.status_code >= 400 or (isinstance(body, dict) and body.get("code") not in (0, None)):
            sys.exit(f"M豆 接口出错（HTTP {resp.status_code}）：{json.dumps(body, ensure_ascii=False)[:500]}")
        return body.get("data") if isinstance(body, dict) and "data" in body else body

    def app(self, suffix: str) -> str:
        return f"/apps/{self.app_id}{suffix}"


def show(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


# ---------- 构建上下文 ----------

def context_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *CONTEXT_PATHS],
        cwd=ROOT, check=True, capture_output=True,
    ).stdout.decode()
    files = sorted({ROOT / p for p in out.split("\0") if p})
    return [f for f in files if f.is_file() and f.name != ".gitkeep"]


def stage(out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    names = ["Dockerfile"]
    shutil.copy2(ROOT / "deploy" / "Dockerfile", out_dir / "Dockerfile")
    for src in context_files():
        rel = src.relative_to(ROOT)
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        names.append(str(rel))
    return names


def package() -> tuple[Path, list[str]]:
    tmp = Path(tempfile.mkdtemp(prefix="r2s-ctx-"))
    names = stage(tmp / "ctx")
    archive = tmp / "build-context.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name in names:
            tar.add(tmp / "ctx" / name, arcname=name)
    size_mb = archive.stat().st_size / 2**20
    if size_mb > MAX_PACKAGE_MB:
        sys.exit(f"构建包 {size_mb:.1f} MB，超过 {MAX_PACKAGE_MB} MB")
    return archive, names


# ---------- 命令 ----------

def cmd_stage(args: argparse.Namespace) -> None:
    names = stage(Path(args.out))
    print(f"已生成构建上下文 {args.out}（{len(names)} 个文件）")


def cmd_package(_: argparse.Namespace) -> None:
    archive, names = package()
    print(f"{archive}（{archive.stat().st_size / 2**20:.2f} MB，{len(names)} 个文件）")
    for name in names:
        print("  ", name)


def _check_gap(app_id: int, force: bool) -> None:
    if not STATE_FILE.exists() or force:
        return
    last = json.loads(STATE_FILE.read_text()).get(str(app_id), 0)
    wait = REDEPLOY_GAP_S - (time.time() - last)
    if wait > 0:
        sys.exit(f"距上次触发构建不到 5 分钟，请 {int(wait)} 秒后再试（或加 --force）")


def _mark_deploy(app_id: int) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    state[str(app_id)] = time.time()
    STATE_FILE.write_text(json.dumps(state))


def cmd_deploy(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    _check_gap(args.app, args.force)
    archive, names = package()
    print(f"上传构建包：{archive.stat().st_size / 2**20:.2f} MB，{len(names)} 个文件")
    with archive.open("rb") as fh:
        data = {"componentId": str(args.component)} if args.component else {}
        record = m.call("POST", m.app("/build-and-deploy"), files={"file": ("build-context.tar.gz", fh, "application/gzip")}, data=data)
    _mark_deploy(args.app)
    record_id = record.get("id")
    print(f"部署记录 #{record_id}：{record.get('status')}")
    deadline = time.time() + args.timeout
    status: dict[str, Any] = record
    while status.get("status") == "building" and time.time() < deadline:
        time.sleep(10)
        status = m.call("GET", m.app(f"/deploy/status/{record_id}"))
        print(f"  构建状态：{status.get('status')}")
    if status.get("status") != "success":
        show(status)
        sys.exit("构建未成功；按 M豆 文档，先等 1–2 分钟再查组件状态，不要立刻重试")
    print("构建成功，等待组件运行…")
    cmd_wait(args)


def _component_status(m: Mdou, component: int | None) -> dict[str, Any]:
    if component:
        detail = m.call("GET", m.app(f"/components/{component}/detail")) or {}
        bean = detail.get("bean") if isinstance(detail, dict) and isinstance(detail.get("bean"), dict) else detail
        return {"status": (bean or {}).get("status"), "detail": bean}
    return m.call("GET", m.app("/component-status")) or {}


def cmd_wait(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    deadline = time.time() + 300
    while True:
        current = _component_status(m, args.component)
        state = current.get("status")
        print(f"  组件状态：{state}")
        if state == "running":
            return
        if state in ("abnormal", "some_abnormal", "closed", "undeploy") or time.time() > deadline:
            sys.exit("组件没有正常运行，请看日志：uv run python deploy/mdou.py logs")
        time.sleep(10)


def cmd_status(args: argparse.Namespace) -> None:
    show(Mdou(args.app).call("GET", f"/apps/{args.app}/component-status"))


def cmd_components(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    rows = m.call("GET", m.app("/components")) or []
    for row in rows:
        row.pop("envVars", None)  # 不打印环境变量
    show(rows)


def cmd_detail(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    show(_strip_env_values(m.call("GET", m.app(f"/components/{args.component}/detail"))))


def _strip_env_values(node: Any) -> Any:
    """组件详情里可能带环境变量，值一律隐藏。"""
    if isinstance(node, dict):
        return {k: ("（已隐藏）" if k.lower() in ("attr_value", "value", "envs_value") else _strip_env_values(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [_strip_env_values(v) for v in node]
    return node


def cmd_create(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    body = {
        "componentName": args.name, "componentAlias": args.alias, "componentType": args.type,
        "image": args.image, "cmd": args.cmd or "", "containerPort": args.port, "minNode": 1,
        "minCpu": args.cpu, "minMemory": args.memory, "isDeploy": args.deploy,
    }
    show(m.call("POST", m.app("/components"), json=body))


def cmd_envs(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    rows = m.call("GET", m.app(f"/components/{args.component}/envs")) or []
    for row in rows:
        print(f"  {row.get('name')}（{row.get('scope')}，值 {len(str(row.get('value') or ''))} 字符）")


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip()
    return values


def cmd_set_envs(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    wanted = _read_env_file(Path(args.file))
    current = m.call("GET", m.app(f"/components/{args.component}/envs")) or []
    merged = {row["name"]: row for row in current if row.get("name")}
    for name, value in wanted.items():
        row = merged.get(name, {"name": name, "scope": "inner", "note": ""})
        merged[name] = {**row, "value": value}
    m.call("PUT", m.app(f"/components/{args.component}/envs"), json={"envs": list(merged.values())})
    print(f"已写入 {len(wanted)} 个变量：{', '.join(wanted)}（需要 operate --action upgrade 后生效）")


def cmd_port(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    show(m.call("POST", m.app("/ensure-port"), params={"port": args.port, "protocol": "http", "componentId": args.component}))


def cmd_domain(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    show(m.call("POST", m.app("/ensure-domain"), params={"port": args.port, "componentId": args.component}))


def cmd_operate(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    show(m.call("POST", m.app(f"/components/{args.component}/operate"), json={"action": args.action}))


def cmd_logs(args: argparse.Namespace) -> None:
    m = Mdou(args.app)
    params = {"minutes": args.minutes}
    if args.component:
        params["componentId"] = args.component
    show(m.call("GET", m.app("/container-logs"), params=params))


def main() -> None:
    parser = argparse.ArgumentParser(description="M豆 部署助手")
    parser.add_argument("--app", type=int, default=int(os.environ.get("MDOU_APP_ID", DEFAULT_APP_ID)))
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("stage"); p.add_argument("--out", required=True); p.set_defaults(func=cmd_stage)
    sub.add_parser("package").set_defaults(func=cmd_package)
    sub.add_parser("status").set_defaults(func=cmd_status)
    sub.add_parser("components").set_defaults(func=cmd_components)

    p = sub.add_parser("detail"); p.add_argument("-c", "--component", type=int, required=True); p.set_defaults(func=cmd_detail)

    p = sub.add_parser("deploy")
    p.add_argument("-c", "--component", type=int)
    p.add_argument("--timeout", type=int, default=1200)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_deploy)

    p = sub.add_parser("wait"); p.add_argument("-c", "--component", type=int); p.set_defaults(func=cmd_wait)

    p = sub.add_parser("create")
    p.add_argument("--name", required=True)
    p.add_argument("--alias", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--type", default="其他")
    p.add_argument("--cmd")
    p.add_argument("--cpu", type=int, default=500)
    p.add_argument("--memory", type=int, default=512)
    p.add_argument("--deploy", action="store_true")
    p.set_defaults(func=cmd_create)

    p = sub.add_parser("envs"); p.add_argument("-c", "--component", type=int, required=True); p.set_defaults(func=cmd_envs)
    p = sub.add_parser("set-envs")
    p.add_argument("-c", "--component", type=int, required=True)
    p.add_argument("--file", required=True)
    p.set_defaults(func=cmd_set_envs)

    for name, func in (("port", cmd_port), ("domain", cmd_domain)):
        p = sub.add_parser(name)
        p.add_argument("-c", "--component", type=int, required=True)
        p.add_argument("--port", type=int, required=True)
        p.set_defaults(func=func)

    p = sub.add_parser("operate")
    p.add_argument("-c", "--component", type=int, required=True)
    p.add_argument("--action", choices=["start", "stop", "upgrade", "deploy"], required=True)
    p.set_defaults(func=cmd_operate)

    p = sub.add_parser("logs"); p.add_argument("--minutes", type=int, default=15); p.add_argument("-c", "--component", type=int)
    p.set_defaults(func=cmd_logs)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
