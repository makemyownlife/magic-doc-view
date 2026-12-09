use crate::core::logging_component::setup_logging;
use axum::Router;
use std::net::SocketAddr;

// 模块声明（bin 与 lib 各自编译一遍源码树）
mod controller;
mod core;
mod domain;
mod job;
mod repository;
mod service;

// anyhow: Rust 错误处理库，提供 Result 类型别名和便捷的错误处理宏
async fn run() -> anyhow::Result<()> {
    // 初始化基础组件
    initialize().await?;
    // 启动服务
    start_services().await
}

async fn initialize() -> anyhow::Result<()> {
    // 初始化日志
    setup_logging()?;
    Ok(())
}

async fn start_services() -> anyhow::Result<()> {
    log::info!("Starting services...");

    // 加载配置文件
    let config = core::config_component::AppConfig::load()?;
    log::info!("Loaded config for environment: {}", config.app.environment);

    // 初始化 Redis 客户端
    let redis_url = config.redis.build_url();
    let redis_client = core::redis_component::RedisClient::new(&redis_url)?;
    let redis = std::sync::Arc::new(redis_client);
    log::info!("Redis client initialized");

    // 初始化数据库连接（默认 SQLite 嵌入式；driver 可切换 MySQL）
    let db_url = config.database.build_url()?;
    let (max_conn, connect_timeout, acquire_timeout, idle_timeout) = config.database.pool_config();
    let db_client = core::db_component::DbComponent::new(
        &db_url,
        max_conn,
        connect_timeout,
        acquire_timeout,
        idle_timeout,
    )
    .await?;
    let db = db_client.into_connection();
    if config.database.driver == "mysql" {
        log::info!(
            "MySQL database connected: {}, session timezone: {}",
            config.database.mysql.as_ref().map(|m| m.database.as_str()).unwrap_or(""),
            config.database.mysql.as_ref().map(|m| m.timezone.as_str()).unwrap_or("")
        );
    } else {
        log::info!("SQLite database connected: {}", config.database.sqlite.path);
    }

    // 初始化表结构（SQLite 无外部建表环节，启动时 CREATE TABLE IF NOT EXISTS）
    repository::schema::init_schema(db.as_ref(), &config.database.driver).await?;

    // 初始化定时任务（依赖数据库与 Redis 连接，置于建连之后）
    job::init_jobs(db.clone(), redis.clone());

    // 初始化限流组件
    let rate_limiter = core::rate_limit_component::RateLimiterComponent::new(
        redis.clone(),
        config.rate_limit.scenes.clone(),
    );
    let rate_limiter = std::sync::Arc::new(rate_limiter);
    log::info!("Rate limiter initialized with scenes: {:?}", config.rate_limit.scenes);

    // 文档预览业务配置：产物目录不存在时创建（本地/线上通吃）
    std::fs::create_dir_all(&config.doc.output_dir)?;
    if config.doc.preview.sign_secret == "dev-only-secret-change-me" {
        log::warn!("doc.preview.sign_secret 仍为开发默认值，生产部署必须更换");
    }
    let doc_config = std::sync::Arc::new(config.doc.clone());

    if let Some(auth) = &config.auth {
        log::info!("调用方签名认证已启用: clientId={}", auth.client_id);
    }
    let auth_config = config.auth.clone().map(std::sync::Arc::new);

    // 创建应用状态
    let app_state =
        core::db_component::AppState::new(redis, db, rate_limiter, doc_config, auth_config);

    // 挂载 controller 提供的所有路由
    let app: Router = controller::create_router(app_state);

    // 监听地址
    let addr: SocketAddr = format!("{}:{}", config.server.host, config.server.port)
        .parse()
        .unwrap();
    log::info!("HTTP server listening on {}", addr);

    // into_make_service_with_connect_info 使 handler 可提取 ConnectInfo<SocketAddr>
    // （限流场景用客户端 IP 作 user_id）
    axum::serve(
        tokio::net::TcpListener::bind(addr).await?,
        app.into_make_service_with_connect_info::<SocketAddr>(),
    )
    .await?;
    Ok(())
}

/// 主函数入口点
///
/// 使用 tokio 异步运行时启动应用程序。
///
/// # 返回值
///
/// * `anyhow::Result<()>` - 返回操作结果，Ok 表示成功启动，Err 包含具体的错误信息
#[tokio::main]
async fn main() -> anyhow::Result<()> {
    // 启动服务
    run().await
}
