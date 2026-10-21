#!/usr/bin/env bash
# 本地构建镜像 review2scene:local（web+api 与 worker 共用）。
# 仓库路径含中文和全角括号，Docker 构建会话不接受非 ASCII 路径，所以先把构建上下文
# 复制到 /tmp 下的临时目录再构建；内容与上传到 M豆 的构建包完全相同。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CTX="$(mktemp -d /tmp/r2s-build.XXXXXX)"
trap 'rm -rf "$CTX"' EXIT
(cd "$ROOT" && uv run python deploy/mdou.py stage --out "$CTX")
docker build -t review2scene:local "$CTX"
