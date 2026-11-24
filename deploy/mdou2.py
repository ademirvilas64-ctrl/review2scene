"""mdou2 部署：上传源码 → 云端构建 → 发布到 https://review2scene--mdou2.modelbest.co 。

在仓库根目录运行：
  uv run python deploy/mdou2.py deploy        # 上传、构建、发布，约 6 分钟；数据库沿用正在运行的版本
  uv run python deploy/mdou2.py deploy --db   # 数据库也换成这次构建的（改了 Dockerfile.postgres 或 db-entrypoint.sh 时）
  uv run python deploy/mdou2.py status        # 各组件状态与健康检查

前提：appctl 已登录（appctl auth login）、装了 mdou2 部署技能（用它的 upload.sh 上传）。
密钥只放本机 .env.mdou2（git 忽略），本脚本不打印任何值。组件结构与平台的坑见 deploy/MDOU.md。
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

ROOT = Path(__file__).resolve().parent.parent
SLUG = "review2scene--mdou2"
SITE = f"https://{SLUG}.modelbest.co"
REPO_URL = "https://codehub.devcloud.cn-north-4.huaweicloud.com/dd24575f5a4a4b9abfbdbf7e2d0061bd/review2scene--mdou2.git"
SECRETS_FILE = ROOT / ".env.mdou2"
SECRET_NAMES = ("ADMIN_TOKEN", "PROBE_TOKEN", "MODEL_SECRET_KEY", "POSTGRES_PASSWORD", "XHS_MCP_TOKEN")
SKILL_DIR = Path.home() / ".claude" / "skills" / "mdou2-deploy"
# 只上传构建要用的文件；git 忽略的（.env*、node_modules、dist…）不进包
UPLOAD_PATHS = ["app", "web", "requirements.txt", "deploy/Dockerfile", "deploy/Dockerfile.postgres",
                "deploy/db-entrypoint.sh", "deploy/Dockerfile.xhs"]
PGDATA = "/var/lib/postgresql/data/r2s"  # 换成新目录就是一个空库：已有目录会跳过初始化
XHS_URL = f"http://{SLUG}-xhs:18060"

_secrets: dict[str, str] = {}


class AppctlError(RuntimeError):
    pass


def load_secrets() -> dict[str, str]:
    if not SECRETS_FILE.exists():
        sys.exit(f"缺少 {SECRETS_FILE.name}（生产环境密钥），见 deploy/MDOU.md")
    values: dict[str, str] = {}
    for line in SECRETS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            values[name.strip()] = value.strip()
    missing = [name for name in SECRET_NAMES if not values.get(name)]
    if missing:
        sys.exit(f"{SECRETS_FILE.name} 缺少 {', '.join(missing)}")
    _secrets.update(values)
    return values


def redact(text: str) -> str:
    for value in _secrets.values():
        text = text.replace(value, "***")
    return text


def appctl(*args: str) -> dict[str, Any]:
    proc = subprocess.run(["appctl", *args], capture_output=True, text=True)
    if proc.returncode == 10:
        sys.exit("发布工具要重新登录：在终端运行 appctl auth login，再重试")
    try:
        body, _ = json.JSONDecoder().raw_decode(proc.stdout.strip())
    except ValueError:
        body = {}
    if proc.returncode != 0:
        message = (body.get("error") or {}).get("message") or proc.stderr.strip()[-500:] or f"退出码 {proc.returncode}"
        label = " ".join(a for a in args[:2] if not a.startswith("-"))
        raise AppctlError(redact(f"appctl {label}：{message}"))
    return body


def components_spec() -> list[dict[str, Any]]:
    common = {"repositoryUrl": REPO_URL, "branch": "main", "buildContext": ".", "resourceTier": "medium"}
    return [
        # 启动时最多等数据库 3 分钟，这段时间健康检查不算失败
        {"name": "web", **common, "dockerfilePath": "deploy/Dockerfile", "containerPort": 8000,
         "healthPath": "/api/health", "routePaths": ["/"], "startupGraceSeconds": 240},
        {"name": "worker", **common, "dockerfilePath": "deploy/Dockerfile", "containerPort": 8080},
        {"name": "db", **common, "dockerfilePath": "deploy/Dockerfile.postgres", "containerPort": 5432,
         "volumes": [
             {"name": "pgdata", "kind": "persistent", "mountPath": "/var/lib/postgresql/data", "sizeMi": 5120},
             # 容器根目录只读，官方镜像初始化时要在套接字目录里建文件
             {"name": "pgrun", "kind": "persistent", "mountPath": "/var/run/postgresql", "sizeMi": 1024},
         ]},
        # 小红书组件每次操作开一个浏览器，等扫码时浏览器开着约 1 GB，所以档位比别的组件高一档
        {"name": "xhs", **common, "resourceTier": "large", "dockerfilePath": "deploy/Dockerfile.xhs",
         "containerPort": 18060, "healthPath": "/health",
         "volumes": [{"name": "xhsdata", "kind": "persistent", "mountPath": "/app/data", "sizeMi": 1024}]},
    ]


def desired_env(s: dict[str, str]) -> dict[str, dict[str, str]]:
    # 组件之间按服务名 <应用>-<组件> 互访
    db_url = f"postgresql://r2s:{quote(s['POSTGRES_PASSWORD'], safe='')}@{SLUG}-db:5432/r2s"
    xhs = {"XHS_MCP_URL": XHS_URL, "XHS_MCP_TOKEN": s["XHS_MCP_TOKEN"]}
    return {
        "web": {"DATABASE_URL": db_url, "MODEL_SECRET_KEY": s["MODEL_SECRET_KEY"],
                "ADMIN_TOKEN": s["ADMIN_TOKEN"], "PROBE_TOKEN": s["PROBE_TOKEN"], **xhs},
        "worker": {"APP_ROLE": "worker", "DATABASE_URL": db_url, "MODEL_SECRET_KEY": s["MODEL_SECRET_KEY"], **xhs},
        "db": {"POSTGRES_USER": "r2s", "POSTGRES_DB": "r2s", "POSTGRES_PASSWORD": s["POSTGRES_PASSWORD"],
               "PGDATA": PGDATA},
        "xhs": {"AUTH_TOKEN": s["XHS_MCP_TOKEN"]},
    }


def list_components() -> list[dict[str, Any]]:
    return appctl("components", "list", "--workload", SLUG, "--env", "prod")["data"]["items"]


def runtime_components() -> list[dict[str, Any]]:
    return appctl("runtime", "show", "--workload", SLUG, "--env", "prod")["data"].get("components") or []


def sync_build_settings() -> None:
    """平台按登记的仓库、分支、Dockerfile 构建，构建前先对齐。"""
    current = {c["name"]: c for c in list_components()}
    for spec in components_spec():
        have = current.get(spec["name"])
        if have is None:
            sys.exit(f"平台上没有组件 {spec['name']}，登记方法见 deploy/MDOU.md")
        pairs = {
            "--repository": (have.get("repositoryUrl"), spec["repositoryUrl"]),
            "--branch": (have.get("repositoryBranch"), spec["branch"]),
            "--build-context": (have.get("buildContext") or ".", spec["buildContext"]),
            "--dockerfile": (have.get("dockerfilePath"), spec["dockerfilePath"]),
        }
        args = [x for flag, (old, new) in pairs.items() if old != new for x in (flag, new)]
        if args:
            appctl("components", "update", "--name", spec["name"], "--workload", SLUG, *args)
            print(f"  {spec['name']}：已更新 {' '.join(args[::2])}")


def upload() -> str:
    version = (SKILL_DIR / "VERSION").read_text(encoding="utf-8").strip()
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *UPLOAD_PATHS],
        cwd=ROOT, check=True, capture_output=True,
    ).stdout.decode()
    files = sorted({p for p in listed.split("\0") if p and (ROOT / p).is_file()})
    with tempfile.TemporaryDirectory(prefix="r2s-mdou2-") as tmp:
        for rel in files:
            dest = Path(tmp) / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dest)
        proc = subprocess.run(["bash", str(SKILL_DIR / "upload.sh"), SLUG, version],
                              cwd=tmp, capture_output=True, text=True)
    if proc.returncode == 10:
        sys.exit("发布工具要重新登录：在终端运行 appctl auth login，再重试")
    if proc.returncode != 0:
        sys.exit(f"上传失败（退出码 {proc.returncode}）：{(proc.stdout + proc.stderr).strip()[-400:]}")
    commit = json.loads(proc.stdout)["commit"]
    print(f"  已上传 {len(files)} 个文件，版本 {commit[:8]}")
    return commit


def build(commit: str) -> dict[str, str]:
    data = appctl("build", "run", "--workload", SLUG, "--env", "prod", "--wait")["data"]
    if data.get("status") != "SUCCEEDED":
        sys.exit(f"构建没成功（构建号 {data.get('pipelineRun')}）：{data.get('errorSummary') or data.get('status')}")
    if data.get("sourceCommit") != commit:
        sys.exit("构建的不是刚上传的版本：可能有人同时在更新这个应用，稍后再试")
    return {c["name"]: c["image"] for c in data["components"]}


def running_db_image() -> str | None:
    for comp in runtime_components():
        if comp["name"] == "db":
            pods = [p for p in comp.get("pods") or [] if p.get("generation") == "current"]
            return pods[0]["image"] if pods else None
    return None


def publish(images: dict[str, str], commit: str, env: dict[str, dict[str, str]]) -> None:
    components = []
    for spec in components_spec():
        variables = [{"name": k, "value": v} for k, v in env[spec["name"]].items()]
        # prod 另有一层变量且优先于基础层；两层写成一样，平台上不留旧值
        components.append({**spec, "env": variables, "envOverrides": {"prod": variables}})
    manifest = {"slug": SLUG, "displayName": "口碑场景工坊", "description": "由 mdou2 发布",
                "environment": "prod", "components": components}
    image_args = [x for name, image in images.items() for x in ("--image", f"{name}={image}")]
    with tempfile.TemporaryDirectory(prefix="r2s-mdou2-") as tmp:
        path = Path(tmp) / "app.yaml"  # JSON 也是合法的 YAML
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        appctl("up", "-f", str(path), "--env", "prod", "--wait", "--source-commit", commit, *image_args)


def check_env(env: dict[str, dict[str, str]]) -> None:
    for comp in list_components():
        want = env.get(comp["name"])
        if want is None:
            continue
        have = {e["name"]: e.get("value") for e in ((comp.get("envOverrides") or {}).get("prod") or [])}
        wrong = sorted(k for k, v in want.items() if have.get(k) != v)
        if wrong:
            sys.exit(f"{comp['name']} 的环境变量 {', '.join(wrong)} 没生效，请联系 mdou2 维护者")
        if extra := sorted(set(have) - set(want)):
            print(f"  注意：{comp['name']} 上还有 {', '.join(extra)}，脚本不删，不用时到应用平台页面删除")


def health() -> str:
    try:
        body = httpx.get(f"{SITE}/api/health", timeout=15).json()
        return f"服务 {body.get('status')}，数据库 {body.get('db')}"
    except (httpx.HTTPError, ValueError) as exc:
        return f"打不开（{type(exc).__name__}）"


def cmd_deploy(args: argparse.Namespace) -> None:
    env = desired_env(load_secrets())
    print("1/5 核对构建设置")
    sync_build_settings()
    print("2/5 上传源码")
    commit = upload()
    print("3/5 云端构建，约 4 分钟")
    images = build(commit)
    # 镜像摘要每次构建都会变，不沿用的话每次发代码数据库都要重启一次
    if not args.db and (db_image := running_db_image()):
        images["db"] = db_image
        print("  数据库沿用正在运行的版本")
    print("4/5 发布，约 2 分钟")
    publish(images, commit, env)
    print("5/5 核对")
    check_env(env)
    print(f"完成：{SITE}  {health()}")


def cmd_status(_: argparse.Namespace) -> None:
    for comp in runtime_components():
        for pod in comp.get("pods") or []:
            print(f"{comp['name']:7} {str(pod.get('status')):8} 重启 {pod.get('restartCount')} 次  {pod.get('reason') or ''}")
    print(f"健康检查：{health()}")
    print(f"访问地址：{SITE}")


def main() -> None:
    parser = argparse.ArgumentParser(description="mdou2 部署")
    sub = parser.add_subparsers(dest="cmd", required=True)
    deploy = sub.add_parser("deploy", help="上传、构建、发布")
    deploy.add_argument("--db", action="store_true", help="数据库也换成这次构建的")
    deploy.set_defaults(func=cmd_deploy)
    sub.add_parser("status", help="组件状态与健康检查").set_defaults(func=cmd_status)
    args = parser.parse_args()
    try:
        args.func(args)
    except AppctlError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
