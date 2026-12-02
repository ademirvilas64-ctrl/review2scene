# 场景找一找（原口碑场景工坊）：web+api 与 worker 共用这一个镜像，用环境变量 APP_ROLE=web|worker 区分。
# M豆 云端构建访问不了 Docker Hub / npmjs / PyPI 官方源，基础镜像和依赖都走国内镜像源。
# 不加 "# syntax=" 指令：它会去 Docker Hub 拉构建前端镜像。

# ---- 前端构建 ----
FROM docker.m.daocloud.io/library/node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm config set registry https://registry.npmmirror.com && npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- 运行镜像 ----
FROM docker.m.daocloud.io/library/python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY requirements.txt ./
RUN pip install --require-hashes -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
COPY app/ ./app/
COPY --from=web /web/dist ./web/dist
RUN useradd --system --uid 10001 --no-create-home r2s
USER 10001
ENV APP_ROLE=web PORT=8000 WEB_DIST=/srv/web/dist
EXPOSE 8000
CMD ["python", "-m", "app"]
