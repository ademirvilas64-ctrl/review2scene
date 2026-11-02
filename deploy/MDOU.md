# M豆 组件说明

应用：口碑场景工坊（`review2scene`）。M0 阶段在开发环境：应用 ID 279，域名 `review2scene.ali-dev.modelbest.co`（办公网 / VPN 可访问）。
上线生产环境时另建应用（域名 `review2scene.modelbest.co`），组件按下表重建，再跑一遍平台检测。

| 组件 | 镜像来源 | 端口 | 环境变量（值在本机 `.env.mdou.*`，不进仓库） | 说明 |
|---|---|---|---|---|
| web+api（默认组件 276） | 源码上传、云端按 `deploy/Dockerfile` 构建 | 8000（HTTP，绑定域名） | `APP_ROLE=web`、`DATABASE_URL`、`MODEL_SECRET_KEY`、`ADMIN_TOKEN`、`PROBE_TOKEN`、`XHS_MCP_URL`、`XHS_MCP_TOKEN` | FastAPI，同时托管前端；启动时自动执行数据库迁移 |
| worker | 同上（同一个 Dockerfile） | 无 | `APP_ROLE=worker`、`DATABASE_URL`、`MODEL_SECRET_KEY` | 任务循环：采集、抽取、主题与场景单元、写卡、与场景库比对 |
| db | `docker.m.daocloud.io/library/postgres:16-bookworm` | 5432（只对内） | `POSTGRES_USER`、`POSTGRES_DB`、`POSTGRES_PASSWORD`、`PGDATA` | 数据目录需要持久化存储（M0 ④ 验证） |
| xhs（M0 ⑦ 临时，M5 正式） | `crpi-hocnvtkomt7w9v8t.cn-beijing.personal.cr.aliyuncs.com/xpzouying/xiaohongshu-mcp@sha256:5bc690d0…b602`（v2.5.5，与 Docker Hub 同一摘要） | 18060（只对内） | `AUTH_TOKEN`、`COOKIES_PATH`、`HOME`、`XDG_CONFIG_HOME` | 只开放只读工具；检测完清除登录态并删除组件 |

## 部署流程

1. `uv run python deploy/mdou.py set-envs -c <组件> --file .env.mdou.<组件>`：写环境变量（只合并，不删已有变量）。
2. `uv run python deploy/mdou.py deploy -c <组件>`：打包 `app/`、`web/`、`requirements.txt` 和 Dockerfile（git 忽略的文件不进包），上传后轮询构建与组件状态。
3. 首次部署 web 后：`port -c 276 --port 8000`、`domain -c 276 --port 8000`，把域名指到 8000 端口。
4. 改了环境变量：`operate -c <组件> --action upgrade` 滚动重启生效。

## 注意

- `MODEL_SECRET_KEY` 在 web 和 worker 上必须是同一个值（web 存模型 Key 时加密，worker 调模型时解密），只生成一次，换了就解不开已存的 Key。`ADMIN_TOKEN` 只给 web。

- 同一应用 5 分钟内不要重复触发构建（M豆 文档：会被 Rainbond 限频）；`mdou.py` 会拦住。
- 应用在「M豆 公共空间」：同空间成员可能看得到组件的环境变量、进得了容器终端。存放模型 Key、小红书登录态之前，要先确认权限或换到独立团队空间（见 docs/PROGRESS.md）。
