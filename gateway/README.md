# doc-view-gateway

文档预览服务的网关层（Rust / Axum），负责接收源文件 URL、下发转码任务、签发预览地址。

骨架参考 `douyin-assistant/douyin-gateway` 拷贝。

## 模块结构

```
src/
├── main.rs            # 入口：初始化日志/Redis/DB/定时任务/限流，启动 HTTP 服务
├── lib.rs             # 模块声明
├── core/              # 框架组件
│   ├── config_component.rs    # config.yaml 配置加载（含 doc 业务配置段）
│   ├── db_component.rs        # 数据库连接池（Sea-ORM）+ AppState
│   ├── redis_component.rs     # Redis 连接池（deadpool-redis）
│   ├── lock_component.rs      # Redisson 风格分布式锁（可重入 + 看门狗 + Pub/Sub 唤醒）
│   ├── rate_limit_component.rs# Redis 分布式限流
│   ├── time_util.rs           # now_cn() 北京时间挂钟（时间戳统一 Rust 侧写入）
│   └── logging_component.rs   # log4rs 日志（控制台 + 滚动文件）
├── controller/
│   ├── mod.rs                 # 路由挂载 + 日志中间件
│   └── doc_controller.rs      # 预览链路 4 个接口（见下）
├── service/
│   ├── doc_task_service.rs    # 创建任务 / 查询状态（DB+Redis 惰性同步）
│   ├── url_validator.rs       # URL 校验：解析 → scheme → SSRF 黑名单（含 DNS 解析）→ 扩展名白名单
│   └── preview_sign_service.rs# 预览地址 HMAC-SHA256 签名（签名+过期，可多次使用）
├── repository/
│   ├── schema.rs              # 双方言 DDL（doc_task 表）+ 启动建表
│   └── doc_task.rs            # doc_task Entity + Repository
├── domain/            # DO/DTO/错误码（CommonResult、doc_view 错误码段）
├── static/                    # 前端构建产物落点（view/build.sh 拷入，gitignore，不进版本库）
└── job/               # 定时任务（tokio-cron-scheduler）
```

## API

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/doc/tasks` | 创建转码任务，请求 `{"file_url": "...", "force": false}`；限流 upload 场景（按客户端 IP）。同 URL 按 SHA-256 复用：命中返回原 task_id（已完成附带 `preview_url`），`force=true` 跳过复用强制重转 |
| GET | `/api/doc/tasks/{task_id}` | 查询状态；非终态时读 worker 写的 Redis 状态并惰性回写 DB；success 返回 `preview_url` |
| GET | `/preview/{task_id}?expires=&sign=` | 预览页（验签 → 内嵌 pdf.js 的 HTML） |
| GET | `/api/doc/files/{task_id}?expires=&sign=` | 产物流式下发（验签 → 按 DB 推导产物路径读取；支持单区间 Range/206）。直通任务（PDF/OFD/XLSX，见 `doc.pdf_passthrough`）无盘上产物：产物缺失且任务直通时按模式回源——proxy 反代源 URL / redirect 302 跳源 |

### 转码结果复用（按 URL SHA-256 去重）

- 建任务时对 `file_url`（trim 后原始串，不做规范化）算 SHA-256 存入 `doc_task.url_sha256`，产物文件名即 `{url_sha256}.pdf`
- 建任务先查同 hash 的可复用任务：`success`（产物仍在盘上，或直通任务本无产物）直接返回原 task_id + 签发的 `preview_url`；在途（pending/transcoding，未超过 `doc.reuse.in_flight_ttl_secs`）挂靠等结果；`failed` 忽略、新建任务
- 产物定位由 gateway 侧列推导（hash 或 task_id），不采信 worker 回写的 `preview_path` 拼路径；worker 混部旧版本时靠 `{task_id}.pdf` 回退
- 文件被原地更新后传 `force: true` 强制重转并覆盖旧产物

### 入队 payload 契约（与 worker/domain/task.py 对齐，两侧唯一事实源）

```json
{"task_id": "...", "source_url": "...", "file_name": "...", "file_ext": "docx", "url_sha256": "...", "created_at": "2026-12-08 15:04:05"}
```

### 安全要点

- SSRF：URL 在建任务时做 scheme/内网 IP 黑名单（含 DNS 解析后全量 IP）校验，先于复用查找（收紧白名单对命中缓存的请求同样生效）；worker 跟随重定向的中间跳不校验（已知边界）
- 预览地址：HMAC-SHA256 签名 + 过期时间，同一签名允许多次使用（pdf.js 分片请求带不了自定义 header）
- 产物读取：task_id 仅允许 `[a-zA-Z0-9-]`，文件名由 gateway 侧 `url_sha256`/`task_id` 列推导（非外部输入拼接），防路径穿越

## 开发

```bash
cargo build            # 编译
cargo run              # 启动（默认读取当前目录 config.yaml，可用 CONFIG_PATH 覆盖）
cargo test             # 单元测试
```

启动后验证：

```bash
curl http://127.0.0.1:8094/health
curl http://127.0.0.1:8094/api/test
```

本地联调：`config.yaml` 的 `doc.output_dir` 指到 worker 的产物目录（如 `../worker/data/preview`）。
