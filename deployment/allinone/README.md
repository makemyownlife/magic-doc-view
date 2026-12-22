# allinone：单容器一体化部署

把 **gateway**（Rust，对外 API）与 **worker**（Python + LibreOffice，文档转码）打进同一个镜像、
跑在同一个容器里。对外只暴露 gateway 的 8094 一个端口（worker 的 8095 仅容器内回环监听），
Redis 作为外部依赖。

适用场景：企业现场只想要"一个部署包 + 一个 Redis"，不想分别维护 gateway / worker 两套镜像、
两套配置、两组启停脚本。

## 目录内容

| 文件 | 说明 |
|---|---|
| `Dockerfile` | 多阶段构建：阶段 1 编 gateway，阶段 2 是 Python + LibreOffice 运行时 |
| `docker-compose.yml` | 单服务 `doc-view-allinone` 编排 |
| `entrypoint.sh` | 容器入口：探活 Redis → 起两个进程 → 互为守护 |
| `healthcheck.py` | 容器 healthcheck 探活脚本（gateway + worker 双探活） |
| `config/gateway.yaml` | gateway 现场配置（compose 挂载 `/config` 目录，`GATEWAY_CONFIG_PATH` 指向） |
| `config/worker.yaml` | worker 现场配置（compose 挂载 `/config` 目录，`WORKER_CONFIG_PATH` 指向） |
| `static/` | 预览页覆盖目录（镜像已内置 view 前端构建产物，需要整体替换时才用） |
| `build.sh` | 构建镜像（`-p` 指定平台，`-s` 额外导出 tar） |
| `start.sh` / `stop.sh` / `restart.sh` / `status.sh` / `log.sh` | 启停与查看 |
| `cleanuselessimages.sh` | 清理无用镜像（悬空镜像 / 本部署旧版本镜像 / 构建缓存） |

## 容器内布局

```
/app/bin/gateway            gateway 可执行文件
/app/gateway/               gateway 的 cwd
├── config.yaml             配置（镜像内默认副本；现场配置经 /config 挂载定向）
├── static/                 view 前端构建产物（镜像内置，可覆盖）
├── logs/                   gateway 日志
└── data/                   SQLite 数据文件
/app/worker/                worker 的 cwd
├── main.py ...             worker 源码
├── config.yaml             配置（/config 目录挂载）
├── logs/                   worker 日志
└── tmp/                    转码中间产物
/data/preview/              共享产物目录：worker 写 {url_sha256 或 task_id}.{pdf|html}（xls/xlsx → html），gateway 读同一个文件
```

两个进程各自的 cwd 决定了它们相对路径的解析位置（配置文件、日志目录、静态目录都按 cwd 相对解析），
所以 gateway 与 worker 装在同一个镜像里也不会互相踩路径。

## 协作方式

gateway 与 worker **不互相发起 HTTP 调用**，只通过两个渠道协作：

1. **Redis**（同一个实例、同一个库号 10）
   - 队列 `docview:transcode:queue`：gateway RPUSH，worker BLPOP
   - 死信队列 `docview:transcode:dead`：worker 写
   - 状态 `docview:task:{task_id}`：worker 写，gateway 读
2. **共享产物目录** `/data/preview`
   - worker 转码后写 `{output_dir}/{url_sha256 或 task_id}.{pdf|html}`（同 URL 复用时多任务共享同一份文件；扩展名按源类型分派，xls/xlsx → html）
   - gateway 从同一路径读出来，通过 `/api/doc/files/{id}` 流式下发（支持 Range）

> 两份配置里的 `output_dir` 必须指向同一个路径，改一个就要改另一个。
> Redis 库号同理：gateway 用 `redis.database`，worker 用 `redis.db`，都要是 10。

## 端口

| 端口 | 进程 | 内容 | 是否映射到宿主机 |
|---|---|---|---|
| 8094 | gateway | `/health`、`/api/doc/tasks`、`/preview/{id}`、`/api/doc/files/{id}` | 是（唯一对外端口） |
| 8095 | worker | HTTP 直转 `/api/v1/convert`、Swagger `/docs` | **否**：`http.host` 为 `127.0.0.1`，仅容器内回环 |

worker 的 8095 有意不对宿主机和 `docview-shared` 网络开放：gateway 与前端都不调它，
只有容器内 healthcheck 走 `127.0.0.1` 探活。确需从宿主机调直转接口时，把
`config/worker.yaml` 的 `http.host` 改为 `0.0.0.0` 并在 `docker-compose.yml` 加回 `8095:8095`。

## 快速开始

```bash
cd deployment/allinone

# 1. 准备现场配置（至少改 Redis 地址与 sign_secret）
vim config/gateway.yaml
vim config/worker.yaml

# 2. 构建镜像（上下文是仓库根）
./build.sh                 # 本机架构
./build.sh -p amd64        # 跨架构（Rust 编译跑在 QEMU 模拟下，可能 30 分钟以上，见下文提示）
./build.sh -s              # 同时导出镜像 tar（离线交付）

# 3. 启停
./start.sh
./status.sh
./log.sh
./stop.sh

# 4. 磁盘清理（反复 build 会攒下大量 <none> 悬空镜像，每个近 1GB）
./cleanuselessimages.sh -n    # 先看会删什么（dry-run，不动任何东西）
./cleanuselessimages.sh       # 确认后清理悬空镜像
```

## 现场必须改的配置

| 配置项 | 文件 | 说明 |
|---|---|---|
| `redis.host` / `redis.port` / `redis.password` | 两份配置都要改 | 指向现场 Redis；两份配置的 host/port/库号/密码必须一致 |
| `redis.database`（gateway）/ `redis.db`（worker） | 两份配置 | 必须都是 10，否则队列与状态对不上 |
| `doc.preview.sign_secret` | `config/gateway.yaml` | 默认值是开发用的 `dev-only-secret-change-me`，**必须更换** |
| `doc.output_dir` / `transcode.output_dir` | 两份配置 | 必须是同一个路径，否则 gateway 读不到 worker 的产物 |

Redis 密码留空表示无鉴权；Redis 有密码时填上（gateway 与 worker 都要填）。

## 预览页

`/preview/{task_id}` 验签后读取 `static/preview.html`（相对 gateway 进程 cwd）**原样返回**，
不做任何服务端注入。预览页是纯前端页面（Vue 3 + pdf.js），自行从 URL 解析
`task_id` / `expires` / `sign` 并拼流式地址 `/api/doc/files/{task_id}?expires=&sign=`
（同一签名串），数据防护在流式接口的验签上。

页面即 **view/（Vue 3）前端构建产物**：镜像构建时由 Dockerfile 的 `view-builder` 阶段
现场编译烤入 `/app/gateway/static/`，**开箱即用**（pdf.js 已本地打包，内网部署无 CDN 依赖）。
前端源码改动后重新 `./build.sh` 即可。

需要整体替换预览页时（不重新构建镜像）：把一份含 `preview.html` 的 `static/` 目录放进
`deployment/allinone/static/` 并取消 `docker-compose.yml` 中 static 挂载行的注释。
自备页面需自行从 URL 解析 `task_id`/`expires`/`sign` 并请求流式接口（接口签名规则见
[gateway/README.md](../../gateway/README.md)）。

换路径（不想动 static 目录时）：启动容器时设环境变量 `PREVIEW_TEMPLATE_PATH=/绝对路径/preview.html`。

## 验收清单

部署完成后按以下三步验收「创建任务 → 转码 → 预览」全链路（实测转码 docx 约 3 秒，
取决于源文件下载速度与文档复杂度）：

```bash
# 0. 准备调用方签名（clientId/timestamp/signature 三头，douyin-assistant 同款）
#    signature = Base64(HMAC-SHA256(clientId + timestamp, client_secret))
#    client_id/secret 与 gateway 配置 auth 段一致（view/.env.* 同源）
read -r TS SIG < <(python3 -c "
import hmac, hashlib, base64, time
ts = str(int(time.time() * 1000))
sig = base64.b64encode(hmac.new(b'69abcb7b-0d0f-487c-8786-17927ad62ddb', f'magic-doc-view-web{ts}'.encode(), hashlib.sha256).digest()).decode()
print(ts, sig)
")
AUTH=(-H 'clientId: magic-doc-view-web' -H "timestamp: $TS" -H "signature: $SIG")
# 1. 创建任务。file_url 必须"公网可达"：gateway 有 SSRF 校验，会拒绝内网地址
#    （127/10/172.16/192.168 与裸主机名），本机 http.server 或 docker 网络内文件服务都过不了；
#    扩展名须在 doc.allow_exts 白名单内（pdf/doc/docx/xls/xlsx/ppt/pptx）
curl -s -X POST http://127.0.0.1:8094/api/doc/tasks \
  -H 'Content-Type: application/json' "${AUTH[@]}" \
  -d '{"file_url": "https://<公网地址>/测试.docx", "file_name": "测试.docx"}'
# → {"code":0,"data":{"task_id":"...","status":"pending"}}（缺/错签名 → HTTP 401）

# 2. 轮询状态（海外源下载可能数分钟，签名有效期 1 小时足够）
curl -s "${AUTH[@]}" http://127.0.0.1:8094/api/doc/tasks/<task_id>
# → status=success 时返回带 expires + sign 的 preview_url

# 3. 浏览器打开预览页（pdf.js 渲染，支持分片加载）
open "http://127.0.0.1:8094/preview/<task_id>?expires=<expires>&sign=<sign>"
```

预期结果与检查点：

| 检查项 | 预期 |
|---|---|
| 产物落盘 | `./data/preview/{url_sha256 或 task_id}.{pdf|html}`（宿主机挂载目录，gateway 与 worker 共享；同一 URL 重复建任务命中复用，第二次立刻返回 success + preview_url） |
| PDF 流式下发 | `curl -H "Range: bytes=0-2047" .../api/doc/files/<task_id>?expires=..&sign=..` 返回 **206** |
| 签名防护 | 直接访问 `/preview/<task_id>`（不带 sign）返回 403「预览地址缺少签名参数」 |
| 失败链路 | 把 file_url 换成一个 404 地址重跑：状态回写 `failed`，`error_msg` 带下载失败原因 |

转码产物不会自动清理，验收后可按需删除 `./data/preview/*.pdf` 与 `./tmp/<task_id>/`。

## 离线交付

```bash
# 构建机
./build.sh -p amd64 -s        # 产出 doc-view-allinone:1.0.0-amd64.tar

# 现场服务器
docker load -i doc-view-allinone:1.0.0-amd64.tar
# 然后把 config/ static/ 与本目录的脚本一起拷过去，执行 ./start.sh
```

> 跨架构构建（`-p amd64` / `-p arm64`）时，阶段 1 的 Rust 全量编译跑在 QEMU 模拟下，
> 耗时可能 30 分钟以上。建议在目标架构的机器或 CI 上构建，构建机只做本机架构。

`docker-compose.yml` 里镜像 tag 是 `doc-view-allinone:${IMAGE_VERSION:-1.0.0}-${PLATFORM_TAG:-arm64}`，
与 `build.sh` 的命名规则一致；现场是 amd64 机器时在 `.env` 里设 `PLATFORM_TAG=amd64`。

## 运维要点

- **进程守护**：`entrypoint.sh` 起 worker 与 gateway 两个子进程，任一异常退出就杀掉另一个、
  容器整体退出（exit 1），由 compose 的 `restart: unless-stopped` 拉起，避免半死不活的状态。
- **健康检查**：compose healthcheck 在容器内用 `healthcheck.py` 同时探活 gateway（8094 `/health`）与
  worker（8095 `/api/v1/health`，走 127.0.0.1 回环，不依赖端口映射），`docker ps` 的 STATUS 列
  可直接看出两个进程是否都活着。
- **Redis 探活**：容器启动前会按 worker 配置 ping Redis，连不上就重试
  （`REDIS_WAIT_SECONDS` 默认 180 秒）后退出。这样"Redis 没起来"表现为容器启动失败，
  而不是 worker 静默降级成"只跑 HTTP 直转、不消费队列"。
  Redis 配置默认指向 `my-redis`（deployment/redis 编排的容器名，同在 `docview-shared` 网络）；
  用**独立启动**（`docker run`）的 Redis 时，名字解析不通，需手动接入共享网络：
  `docker network connect docview-shared <redis容器名>`（或改两份配置的 `redis.host` 指向 IP）。
- **优雅退出**：容器 `stop_grace_period` 为 390 秒，覆盖 worker 最坏单任务路径
  （下载 60s + 转码 300s = 360s）；`./stop.sh` 会等它自己收尾。
- **资源上限**：容器限 `mem_limit: 4g` / `cpus: 3` / `pids_limit: 256`（4GB ≈ Python
  worker 0.5G + 2×soffice 2.4G + 余量）。畸形文档导致内存失控时只死本容器，
  不拖垮宿主机；soffice 被 OOM kill 时任务报"转码失败"。
- **持久化**：`data/`（SQLite + 转码产物）、`logs/`、`tmp/` 都在宿主机挂载目录，
  `./stop.sh` 不会删除。转码产物不清理会持续占空间，按需定期清理 `data/preview/`。
- **MySQL**：默认用 SQLite（零外部依赖）。需要 MySQL 时改 `config/gateway.yaml` 的
  `database.driver` 为 `mysql` 并补齐 `database.mysql` 段。
- **磁盘清理**：反复 `./build.sh` 会攒下大量 `<none>` 悬空镜像（旧版本被新标签顶掉后的残留，
  每个近 1GB），用 `./cleanuselessimages.sh` 清：

  | 选项 | 作用 |
  |---|---|
  | （无） | 只清悬空镜像（`<none>`），最安全 |
  | `-a` | 额外清本部署（`doc-view-allinone`）未被任何容器使用的旧版本镜像 |
  | `-b` | 额外清构建缓存（`docker builder prune`） |
  | `-f` | 连当前部署镜像也一起清（`-a` 时默认保留它，免得清完还得重新 build） |
  | `-n` | dry-run，只打印将要清理的内容 |
  | `-y` | 跳过确认直接执行 |

  正在被任何容器（运行中或已停止）使用的镜像不会被删；其它项目的镜像
  （mysql / redis / minio / kkfileview 等）也不会被动。
