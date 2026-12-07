use crate::core::logging_component::setup_logging;
use axum::Router;
use std::net::SocketAddr;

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

    // 初始化 MySQL 数据库连接
    let mysql_url = config.database.mysql.build_url()?;
    let db_client = core::db_component::DbComponent::new(
        &mysql_url,
        config.database.mysql.max_connections,
        config.database.mysql.connect_timeout,
        config.database.mysql.acquire_timeout,
        config.database.mysql.idle_timeout,
    )
    .await?;
    let db = db_client.into_connection();
    log::info!(
        "MySQL database connected: {}, session timezone: {}",
        config.database.mysql.database,
        config.database.mysql.timezone
    );

    // 初始化定时任务（依赖数据库与 Redis 连接，置于建连之后）
    job::init_jobs(db.clone(), redis.clone());

    // 初始化限流组件
    let rate_limiter = core::rate_limit_component::RateLimiterComponent::new(
        redis.clone(),
        config.rate_limit.scenes.clone(),
    );
    let rate_limiter = std::sync::Arc::new(rate_limiter);
    log::info!("Rate limiter initialized with scenes: {:?}", config.rate_limit.scenes);

    // 创建应用状态
    let app_state = core::db_component::AppState::new(redis, db, rate_limiter);

    // 挂载 controller 提供的所有路由
    let app: Router = controller::create_router(app_state);

    // 监听地址
    let addr: SocketAddr = format!("{}:{}", config.server.host, config.server.port)
        .parse()
        .unwrap();
    log::info!("HTTP server listening on {}", addr);

    axum::serve(tokio::net::TcpListener::bind(addr).await?, app).await?;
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
