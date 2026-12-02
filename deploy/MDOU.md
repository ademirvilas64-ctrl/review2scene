# 部署说明

线上地址：**https://review2scene--mdou2.modelbest.co**（公司网络或 VPN 下打开）。
平台：mdou2（公司应用平台 CNAP，https://infra.modelbest.co ，应用 `review2scene--mdou2`，负责人张洛诚）。
2026-11-02 从 M豆（mdou.modelbest.co）迁过来：M豆 的接口证书 10-21 过期、构建服务也连不上，老的开发环境应用（279）不再使用。

## 日常部署

```bash
uv run python deploy/mdou2.py deploy
```

上传源码 → 云端构建 → 发布，约 6 分钟。数据库默认沿用正在运行的版本，不重启；改了 `Dockerfile.postgres` 或 `db-entrypoint.sh` 时加 `--db`。
看状态：`uv run python deploy/mdou2.py status`。

前提：
- 装了发布工具 appctl 并已登录。登录 7 天过期，过期后在终端运行 `appctl auth login`，浏览器里点确认。
- 装了 mdou2 部署技能（脚本借用它的 `upload.sh` 上传）。
- 本机有 `.env.mdou2`（git 忽略，仅本人可读），里面是生产环境的 5 个密钥：
  `ADMIN_TOKEN`（设置页管理员口令；v4.16 起平台检测并入设置，不再要 `PROBE_TOKEN`）、`MODEL_SECRET_KEY`（加密模型 Key 的主密钥）、`POSTGRES_PASSWORD`、
  `XHS_MCP_TOKEN`（web、worker 访问小红书组件的令牌）。
  和本机开发用的 `.env` 是两套。`MODEL_SECRET_KEY` 生成后不要换：换了就解不开设置页里已存的 Key，要重新填。

## 组件

四个组件同在一个应用里，代码仓由平台托管（mdou2 托管模式）。资源档位：小红书组件 large，其余 medium。

| 组件 | Dockerfile | 端口 | 说明 |
|---|---|---|---|
| web | `deploy/Dockerfile` | 8000，对外（路由 `/`，健康检查 `/api/health`，启动宽限 240 秒） | FastAPI + 前端；启动时先等数据库（最多 3 分钟）再跑迁移 |
| worker | `deploy/Dockerfile`（`APP_ROLE=worker`） | 不对外 | 任务循环 |
| db | `deploy/Dockerfile.postgres` | 5432，只对内；**不配健康检查** | 官方 Postgres 16 加启动排队（`deploy/db-entrypoint.sh`）；持久卷 `pgdata`（5 GiB，数据在 `r2s` 子目录）、`pgrun`（1 GiB） |
| xhs | `deploy/Dockerfile.xhs` | 18060，只对内（健康检查 `/health`） | 小红书组件 xiaohongshu-mcp v2.7.4 Intel 版（2026-11-16 起）；持久卷 `xhsdata`（1 GiB，存登录态）；访问令牌 `AUTH_TOKEN` |

环境变量由 `deploy/mdou2.py` 从 `.env.mdou2` 生成后写入，平台上的值不要手改（下次部署会覆盖）。

## 平台的坑（改部署前先看）

- **数据库不在平台支持范围**：mdou2 首页写明"数据库与中间件：不提供，也不协助接入""文件存储仅用于临时文件，不保证长期保留"。
  我们自己跑了 Postgres 容器、挂了持久卷，目前可用，但平台不担保数据。研究数据要靠导出留存。
- **组件互访用服务名** `<应用>-<组件>`：数据库地址是 `review2scene--mdou2-db:5432`，不是 `db`。
- **容器根目录只读**：Postgres 的套接字目录 `/var/run/postgresql` 必须挂卷（`pgrun`），否则官方镜像初始化时建不了库，日志里只有 `database "r2s" does not exist`。
- **数据目录只初始化一次**：`PGDATA` 指向已有目录就跳过建库；要空库，换一个新的子目录名（`deploy/mdou2.py` 里的 `PGDATA`）。
- **滚动发布时新旧数据库实例会同时挂同一个卷**（实测新实例启动约 1 秒后旧实例才停，有时在不同机器上）。Postgres 自带的锁在容器里认不出对方（PID 都是 1），文件锁跨机器也不生效。
  `deploy/db-entrypoint.sh` 用卷上的租约文件排队：在用的实例每 2 秒写一次心跳，正常退出时写 `released`；新实例等到 `released`，或心跳停 30 秒（旧实例被硬杀）才启动。
  没有租约文件时（上一个实例是不写心跳的版本）先等 45 秒。本机用两个容器共用一个卷测过：正常交接、硬杀后接手、原地重启、排队时被停止、从旧版本第一次切换。
  数据库组件不能配健康检查：新实例排队时要算"已就绪"，平台才会去停旧实例。
- **环境变量有两层**：基础层和 prod 层，prod 层优先。脚本两层写成一样；只改一层会出现"改了不生效"。
- **上传包不能有 `.env*`**：平台把 `.env.example` 也当密钥文件拒收。脚本只上传 `app/`、`web/`、`requirements.txt` 和 `deploy/` 下四个构建文件（git 忽略的文件不进包）。
- **资源**：默认档位每个组件 0.25 核、128 MB 内存，跑不动分析任务，已调到 medium。
- **容器出网**（2026-11-02 实测）：汽车之家接口和详情页、场景库网页和 stories.json、小红书网页、llm-center 都能连通；github.com 主站连不上（应用不用它）。
- **小红书组件两个版本**：本机苹果芯片 Mac 用原生版（`deploy/xhs_local.sh`，在终端运行）；线上服务器是 Intel，用 Intel 版镜像（`deploy/Dockerfile.xhs`，按摘要锁定，作者的阿里云镜像源）。
  两边同一版本 v2.7.4、同样的接口。组件每次操作开一个内置浏览器、用完关掉；取二维码后浏览器会开着等扫码最多 4 分钟，期间约 1 GB 内存，所以档位是 large。
  平台容器根目录只读、只有 `/tmp` 可写：登录态写到挂卷的 `/app/data/cookies.json`，`HOME` 和配置目录放到 `/tmp`。本机按同样的限制（只读根目录、非 root、只有 `/tmp` 可写）试跑过：能启动、查登录状态、取到二维码。
  只有平台内部能访问它（没有对外路由），还要带访问令牌；健康检查 `/health` 不用令牌。

## 首次搭建（已完成，留作记录）

1. `appctl workloads apply --slug review2scene--mdou2 --display-name 口碑场景工坊 --description "由 mdou2 发布"`，等管理员审核。
2. 用技能的 `upload.sh` 上传一次源码，平台建好代码仓。
3. `appctl components add` 登记 web、worker、db（仓库地址、分支 main、Dockerfile、端口）。
   2026-11-16 加 xhs：`appctl components add --name xhs … --dockerfile deploy/Dockerfile.xhs --port 18060 --health-path /health --resource-tier large`（不给路由）。
4. 之后都用 `deploy/mdou2.py deploy`。

## 旧平台 M豆（已停用）

`deploy/mdou.py` 是 M豆 的部署助手，平台恢复前用不了；本机 `.env.mdou.*` 是当时的配置。
