# doc-view-gateway

文档预览服务的网关层（Rust / Axum），负责接收文档上传、下发转码任务、签发预览地址。

骨架参考 `douyin-assistant/douyin-gateway` 拷贝，仅保留框架组件，业务代码待补充。

## 模块结构

```
src/
├── main.rs            # 入口：初始化日志/Redis/MySQL/定时任务/限流，启动 HTTP 服务
├── lib.rs             # 模块声明
├── core/              # 框架组件
│   ├── config_component.rs    # config.yaml 配置加载
│   ├── db_component.rs        # MySQL 连接池（Sea-ORM）+ AppState
│   ├── redis_component.rs     # Redis 连接池（deadpool-redis）
│   ├── lock_component.rs      # Redisson 风格分布式锁（可重入 + 看门狗 + Pub/Sub 唤醒）
│   ├── rate_limit_component.rs# Redis 分布式限流
│   └── logging_component.rs   # log4rs 日志（控制台 + 滚动文件）
├── controller/        # HTTP 路由层（目前仅有 /health、/api/test 示例）
├── service/           # 业务逻辑层（待补充）
├── repository/        # 数据访问层（待补充）
├── domain/            # DO/DTO/错误码（CommonResult、doc_view 错误码段）
└── job/               # 定时任务（tokio-cron-scheduler）
```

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
