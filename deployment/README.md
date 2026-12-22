# magic-doc-view 服务器部署包

五个组件（mysql / redis / minio / gateway / worker）的 Docker 编排与启停脚本。每个子目录自包含，可整包拷到服务器，也可单独使用某个组件。结构参考 `douyin-assistant/deployment`。

另有 `allinone/`：把 gateway 与 worker 打进**同一个镜像、同一个容器**，Redis 仍为外部依赖，
适合只要"一个部署包"的现场。

## 目录结构

```
deployment/
├── README.md            # 本文件
├── allinone/            # 单容器一体化（gateway + worker 同镜像同容器）
│   ├── Dockerfile       # 多阶段构建（上下文是仓库根）
│   ├── docker-compose.yml
│   ├── entrypoint.sh    # 探活 Redis → 起两个进程 → 互为守护
│   ├── config/gateway.yaml / config/worker.yaml
│   ├── static/          # 预览页覆盖目录（镜像已内置 view 前端构建产物）
│   ├── build.sh
│   └── start.sh / stop.sh / restart.sh / status.sh / log.sh
├── mysql/               # 数据库（gateway 与 worker 共用 magic_doc_view 库）
│   ├── docker-compose.yml
│   ├── conf/my.cnf      # utf8mb4 + 北京时间
│   ├── init/            # 首次初始化 SQL（可选，仅数据目录为空时执行）
│   ├── .env.example     # 镜像版本 / root 密码 / 端口 / 数据目录
│   └── start.sh / stop.sh / restart.sh / status.sh
├── minio/               # 对象存储（S3 兼容，预留组件；当前应用尚未接入）
│   ├── docker-compose.yml
│   ├── .env.example     # 镜像版本 / root 账号密码 / 端口 / 数据目录
│   └── start.sh / stop.sh / restart.sh / status.sh
├── redis/               # 缓存与转码任务队列（gateway RPUSH / worker BLPOP）
│   ├── docker-compose.yml
│   ├── .env.example
│   └── start.sh / stop.sh / restart.sh / status.sh
├── gateway/             # Rust 网关（源码在仓库 gateway/）
│   ├── Dockerfile       # 镜像配方（上下文是 gateway/ 模块目录）
│   ├── build.sh / deploy.sh    # 开发机侧：构建镜像 / 推送到云服务器
│   ├── docker-compose.yml / config/config.yaml
│   └── start.sh / stop.sh / restart.sh / status.sh / log.sh
└── worker/              # Python 转码 worker（源码在仓库 worker/，镜像内置 LibreOffice）
    ├── Dockerfile       # 镜像配方（上下文是 worker/ 模块目录）
    ├── build.sh
    ├── docker-compose.yml / config/config.yaml
    └── start.sh / stop.sh / restart.sh / status.sh / log.sh
```

## 组件一览

| 子目录 | 容器名 | 对外端口 | 镜像 | 账号 |
|--------|--------|----------|------|------|
| mysql | `mysql` | 3306 | mysql:5.7.36（.env 可改） | root / ilxw |
| redis | `my-redis` | 6379 | redis:7.2（.env 可改） | 密码 123456 |
| minio | `minio` | 9000（S3）/ 9001（控制台） | alpine/minio:RELEASE.2025-10-15（.env 可改） | minioadmin / minioadmin |
| gateway | `doc-view-gateway` | 8094 | doc-view-gateway:1.0.0-amd64 | — |
| worker | `doc-view-worker` | 8095（HTTP 直转 + Swagger `/docs`） | doc-view-worker:1.0.0-arm64 | — |
| allinone | `doc-view-allinone` | 8094（worker 8095 仅容器内回环，不对外） | doc-view-allinone:1.0.0-arm64 | — |

> **容器名不可改**：gateway 的 `config/config.yaml` 和 worker 的 `config/config.yaml` 里数据库 / Redis 主机名写死了 `mysql` / `my-redis`，靠 `docview-shared` 网络按容器名解析。

## 两种部署形态

| | 分组件（mysql / redis / gateway / worker） | allinone |
|---|---|---|
| 镜像数 | 4（业务侧 2） | 1 |
| 容器数 | 4（业务侧 2） | 1 |
| 配置份数 | 4 份 | 2 份（gateway / worker） |
| 外部依赖 | mysql + redis | redis（数据库默认 SQLite） |
| 适用 | 需要 MySQL、多实例扩展 | 企业现场一键部署 |

allinone 详见 [allinone/README.md](allinone/README.md)。两者互斥：同一个现场只选一种，
不要同时起 `doc-view-gateway` / `doc-view-worker` 与 `doc-view-allinone`（端口会冲突）。

## 构建约定（Dockerfile 放哪、上下文是什么）

Dockerfile 统一放 `deployment/<形态>/`，源码目录只留代码；构建上下文跟着镜像需要的源码走：

| 镜像 | Dockerfile | 构建上下文 | 构建命令（入口脚本） |
|---|---|---|---|
| doc-view-gateway | [deployment/gateway/Dockerfile](gateway/Dockerfile) | `gateway/`（模块目录） | `deployment/gateway/build.sh` |
| doc-view-worker | [deployment/worker/Dockerfile](worker/Dockerfile) | `worker/`（模块目录） | `deployment/worker/build.sh` |
| doc-view-allinone | [deployment/allinone/Dockerfile](allinone/Dockerfile) | **仓库根**（需要读 gateway/ 与 worker/ 两份源码） | `deployment/allinone/build.sh` |

约定三条：

1. **Dockerfile 统一放 `deployment/<形态>/`**，并在头部注释写明构建上下文（如 `docker build -f deployment/gateway/Dockerfile gateway/`）
2. **构建上下文跟代码走**：单模块镜像用模块目录做上下文，聚合镜像（allinone）用仓库根——Dockerfile 里的 COPY 路径是相对上下文的，挪 Dockerfile 不影响它们
3. **`.dockerignore` 跟上下文走，与 Dockerfile 无关**：仓库根上下文用根 `.dockerignore`，模块上下文用模块自己的——两套规则独立维护，改排除项时先确认当前构建走的是哪套

日常构建一律走各 `build.sh`（自动定位仓库根与上下文、处理镜像 tag），不要手敲 `docker build`。

## 快速开始（全新服务器）

1. 整包上传本目录到服务器（如 `/data/deployment`）
2. `cd mysql && cp .env.example .env`（按需修改）&& `./start.sh`
   - 首次启动（数据目录为空）自动建库 `magic_doc_view`；建表 SQL 放 `init/` 下（可选）
3. `cd ../redis && ./start.sh`
4. `cd ../minio && cp .env.example .env`（至少改掉 root 密码）&& `./start.sh`（可选，需要对象存储时才装）
5. gateway / worker 不在本包直接 start：由开发机 `deploy.sh` / `build.sh` + `deploy.sh` 推送（见下节），推完后服务器上 `/data/service/<服务名>/` 下同样有一套 start/stop 脚本

日常启停一律进对应子目录：`./start.sh` / `./restart.sh` / `./stop.sh`（查看状态 `./status.sh`，gateway/worker 日志 `./log.sh`）。

> 走 allinone 形态时，第 3 步起 Redis 之后直接 `cd ../allinone && ./build.sh && ./start.sh`，
> 不需要第 4/5 步的推送流程。

## 构建与发布（开发机 → 服务器）

```bash
# gateway（Rust，先编译再构建镜像，支持跨平台）
cd gateway && ./build.sh -p amd64 && ./deploy.sh -m full

# worker（Python + LibreOffice 镜像）
cd worker && ./build.sh -p amd64 && ./deploy.sh
```

- 目标服务器在 deploy.sh 顶部配置（需先配好 SSH 密钥认证）
- 服务器侧目录：`/data/service/doc-view-gateway`、`/data/service/doc-view-worker`，各有一套 start/stop/restart/status 脚本
- gateway / worker 连接的 mysql / redis 地址已对齐容器名（`mysql` / `my-redis`），同网络互通

## 网络与数据

- 全部容器加入 `docview-shared` bridge 网络，容器间用容器名互访；宿主机端口见组件一览
- mysql / redis / minio 数据落各自子目录 `data/`（.env 可指向任意主机路径），`stop.sh` / `down` 不动数据
- gateway / worker 的运行配置在各子目录 `config/` 内（随包入库，服务器端由 deploy.sh 覆盖更新）

## minio 组件说明

- **用途**：S3 兼容对象存储。当前应用（gateway / worker）**尚未接入**，本包是先把依赖
  部署到位，后续要放源文件/转码产物时直接用。
- **端口**：9000 = S3 API，9001 = Web 控制台（`server /data --console-address :9001`）。
- **账号**：`MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`（现行命名，老版本用
  `MINIO_ACCESS_KEY` / `MINIO_SECRET_KEY`）。首次启动、数据目录为空时写入；已有
  数据目录时以库内实际账号为准，**改 .env 不会改已有数据的账号**。
- **镜像**：默认 `alpine/minio`（体积小）；官方镜像写 `minio/minio:<RELEASE 标签>`
  即可，其余配置不变。健康检查按 `mc` → `curl` → `wget` 依次探测，两种镜像都能用。
- **同名校验**：`start.sh` 发现已存在名为 `minio` 但**不是本包创建的**容器时会直接
  报错并给出迁移步骤（判定看 compose 的 working_dir 标签，不只看容器名）——避免把
  别的目录创建的容器连同数据卷一起换掉。
- **与其它组件同用一个 `docview-shared` 网络**，`docker compose down` 时不会动到
  其它容器，但会因该网络仍被占用而报一行 network 移除失败（不影响数据）。

