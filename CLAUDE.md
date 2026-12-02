# 场景找一找（review2scene，v4.16 前叫口碑场景工坊）

团队自助平台：输入车型 → 抓取车主口碑 → 抽取四类体验与拆招引文 → 筛掉座舱以外的事、给原声分级 → 合并需求、写草稿和座舱 idea（用户需求 + 解决方案，按 10 个用车场景分组；v4.15 起，之前的研究仍是场景卡）→ 溯源召回原文 → 导出入库。部署在公司应用平台（mdou2，https://review2scene--mdou2.modelbest.co），公司网络或 VPN 下打开即用，不设登录；设置页凭管理员口令，小红书账号归属绑定它的浏览器（PLAN v4.6、v4.9）。

## 依据
- `docs/PLAN.md` 是唯一依据。设计要变：先改 PLAN.md 并告诉用户，再改代码。
- 对已开发的平台做改造：先在 `docs/changes/` 单独写方案（要求、做法、验收、要用户拍板的口径），用户审核通过后再把定稿同步进 PLAN.md（版本记录 + 受影响章节，链到方案），然后改代码。
- `docs/PROGRESS.md` 记录各里程碑做了什么、做了哪些决定、还有哪些遗留问题；每个里程碑结束时更新。
- 场景卡字段与枚举以场景库为准：https://modelbest-supermate.github.io/cabin-scenario-library/ 。原始字符串含不规则空格，照抄，不要"修正"。

## 工作约定
- 用中文沟通。
- 按里程碑推进（PLAN §14）。每个里程碑开始先给实施计划，用户确认后再写代码。
- 不做方案外的功能或原型。
- 小的实现选择自己定，事后说明；产品和设计层面的取舍交给用户定。
- 提交和推送只在用户要求时做。
- 本地路径含中文、全角括号和空格，shell 命令里的路径一律加引号。

## 旧仓库边界
- 旧仓库 `/Users/m/Documents/Vibe Coding/Innovation product creator`：只读参考，不修改、不上传。
- 只参考 PLAN §12 表中列出的模块，先复制到 `legacy/`（已 gitignore）再看。不跨仓库 import，不用软链接。
- 不照搬旧架构：任务图、Celery、报告、Next.js 都不要。
- 不从旧仓库拿任何密钥或数据（.env、model_secret.key、数据库）。

## 安全规则
- 部署级密钥（加密主密钥、管理员口令、数据库密码、M豆 部署凭证等；v4.16 起不再有探测令牌）只放环境变量，不写进代码、日志和仓库。
- 模型 API Key 由管理员在网站设置页填写，用主密钥加密后存库：界面只显示末 4 位，接口不返回明文，日志不输出。
- 代码里不写死模型名和模型服务地址（PLAN §8.1）。
- 遇到验证码、登录墙、403、跳转 safety.autohome.com.cn：停下来报告，不绕过。
- 小红书只读：只用白名单工具（PLAN §5.2 ④），不发布、不评论、不点赞、不收藏；不替用户登录。
- 引文必须是原文的逐字子串；口碑内容在前端只作为文本节点渲染，不用 innerHTML。
- 车主昵称默认不导出（场景库是公开网页）。

## 技术栈（PLAN §4、§10.4）
- 后端：FastAPI，同时托管前端构建产物；Postgres 兼任务队列（`FOR UPDATE SKIP LOCKED`）；worker 独立进程。
- 前端：React + TypeScript + Vite + React Router + TanStack Query / Virtual；手写 CSS + 变量（PLAN §10.1），不用 UI 组件库；lucide 图标本地打包。
- 采集：汽车之家走 HTTP 接口，不用浏览器（PLAN §5.1）。
- 大模型：OpenAI 兼容接口（公司 llm-center），模型与参数全部来自设置页。

## 目录（PLAN §13）
- `app/`：api、worker、sources、xhs_pool、stages、llm、migrations
- `web/`：前端源码
- `deploy/`：Dockerfile、本地 compose、M豆 组件说明
- `docs/`：PLAN.md、PROGRESS.md
- `tests/`：解析器样本、车型解析回归、枚举校验、引文位置与高亮一致性（含 emoji）、LLM 故障注入、黄金集
- `legacy/`：旧仓库参考拷贝，不上传

## 常用命令（在仓库根目录执行）
- 后端测试：`uv run pytest -q`
  - 要数据库的测试（端到端流水线、任务队列）默认跳过：起一个临时 Postgres、设 `TEST_DATABASE_URL`（库名必须含 test，会被清空）再跑，命令见 `tests/test_pipeline_db.py` 开头
- 用车场景判定的回归样例（PLAN §6.4 v4.10）：改了判定提示词（`app/stages/theme_cell.py` 的 SCENE_PROMPT、SCENE_SIGNALS）就要用真实模型重跑：`docker compose -f deploy/compose.yaml --env-file .env exec worker python -m app.scene_eval`（先 build_local 让容器里是新代码），全部对上后把打印的指纹写进 `app/vocab/scene_cases.json` 的 `passed_prompt_sha`；没更新时 `tests/test_scene_rules.py` 报错
- 原声范围与分级的考题（PLAN §6.9 v4.15，74 条用户打过标的片段）：改了 `app/stages/voices.py` 的 VOICE_PROMPT 就要用真实模型重跑：`docker compose -f deploy/compose.yaml --env-file .env exec worker python -m app.voice_eval`，各项过线后把打印的指纹写进 `app/vocab/voice_cases.json` 的 `passed_prompt_sha`；没更新时 `tests/test_voice_rules.py` 报错
- 前端测试：`npm --prefix web test`（高亮与引文一致性和后端共用 `tests/fixtures/highlight_cases.json`）
- 前端构建：`npm --prefix web run build`（依赖用 `--registry=https://registry.npmmirror.com` 安装）
- 飞书标签有增减：标签底表下载成 Excel 后 `uv run python -I app/tags_import.py <xlsx> app/vocab/feishu_tags.json`，提交生成的 JSON
- 本地整套：`deploy/build_local.sh` 后 `docker compose -f deploy/compose.yaml --env-file .env up -d`，访问 http://127.0.0.1:8000
  - 仓库路径含中文，Docker 不能直接在这里构建；build_local.sh 会先把构建上下文复制到 /tmp
  - 小红书组件（本机测试）：苹果芯片 Mac 上在终端里运行 `bash deploy/xhs_local.sh`（v2.7.4 原生版，Ctrl-C 停止）；compose 里的 xhs 组件只有 Intel 版，在 Mac 上转译运行会卡住
- 部署上线：`uv run python deploy/mdou2.py deploy`（上传、云端构建、发布，约 6 分钟）；状态：`uv run python deploy/mdou2.py status`
  - 前提：appctl 已登录（7 天过期，`appctl auth login`）、装了 mdou2 部署技能；生产密钥在本机 `.env.mdou2`（已 gitignore，和开发用的 `.env` 是两套）
  - 组件、平台的坑和首次搭建记录见 deploy/MDOU.md；旧的 M豆（deploy/mdou.py）已停用
