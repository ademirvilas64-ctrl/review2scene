#!/usr/bin/env bash
# 本机（苹果芯片 Mac）运行小红书组件 xiaohongshu-mcp 原生版，给本机整套测试用（PLAN §5.2 v4.13）。
#
# 为什么不用 compose 里的 xhs 组件：它的镜像只有 Intel 版，在苹果芯片上靠转译运行，打开登录页常常卡住
# （docs/PROGRESS.md 2026-11-13）。线上服务器是 Intel 的，用同一版本的 linux-amd64 版。
#
# - 只监听本机 127.0.0.1:18060；本机整套的 web、worker 经 host.docker.internal 访问
#   （.env 里设 XHS_MCP_URL=http://host.docker.internal:18060，见 deploy/compose.yaml）。
# - 访问令牌取 .env 里的 XHS_MCP_TOKEN，和 web、worker 用的是同一个。
# - 登录态存在 ~/.local/share/review2scene/xhs-mcp/data/cookies.json；组件第一次启动会自己下载浏览器（约 150MB，带校验）。
# - 停止：在这个终端按 Ctrl-C。
set -euo pipefail

VERSION=v2.7.4
SHA256=8e0194952251f6da2e2911bbc30934abec760b8eaa9ee811b0d0358656435673  # GitHub 发布页给的校验值
ASSET=xiaohongshu-mcp-darwin-arm64

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE="$HOME/.local/share/review2scene/xhs-mcp"
BIN="$BASE/$VERSION/$ASSET"

if [ "$(uname -s)-$(uname -m)" != "Darwin-arm64" ]; then
  echo "这个脚本只给苹果芯片 Mac 用；其他电脑用 compose 里的 xhs 组件（--profile xhs）。" >&2
  exit 1
fi

if [ ! -f "$BIN" ]; then
  mkdir -p "$BASE/$VERSION"
  echo "下载 $ASSET $VERSION …"
  /usr/bin/curl -fL --retry 2 -o "$BIN.part" \
    "https://github.com/xpzouying/xiaohongshu-mcp/releases/download/$VERSION/$ASSET"
  mv "$BIN.part" "$BIN"
fi
if [ "$(/usr/bin/shasum -a 256 "$BIN" | cut -d' ' -f1)" != "$SHA256" ]; then
  echo "$BIN 的校验值不对，已删除，请重新运行。" >&2
  rm -f "$BIN"
  exit 1
fi
chmod +x "$BIN"

TOKEN="$(grep '^XHS_MCP_TOKEN=' "$ROOT/.env" | cut -d= -f2- || true)"
if [ -z "$TOKEN" ]; then
  echo "在 .env 里设置 XHS_MCP_TOKEN（web、worker 访问组件用的令牌）。" >&2
  exit 1
fi

mkdir -p "$BASE/data"
cd "$BASE/data"
echo "小红书组件 $VERSION 启动中，监听 127.0.0.1:18060；按 Ctrl-C 停止。"
AUTH_TOKEN="$TOKEN" COOKIES_PATH="$BASE/data/cookies.json" exec "$BIN" -port 127.0.0.1:18060
