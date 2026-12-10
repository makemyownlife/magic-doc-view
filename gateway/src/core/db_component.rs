use sea_orm::{Database, DatabaseConnection};
use std::sync::Arc;

/// 数据库客户端（SQLite / MySQL 通用，由 URL 决定后端）
pub struct DbComponent {
    conn: DatabaseConnection,
}

impl DbComponent {
    /// 创建新的数据库客户端
    ///
    /// `url` 按驱动传 `sqlite://...?mode=rwc` 或 `mysql://...`，
    /// Sea-ORM 会根据 URL scheme 与编译启用的 sqlx 后端路由。
    pub async fn new(
        url: &str,
        max_connections: u32,
        connect_timeout_secs: u64,
        acquire_timeout_secs: u64,
        idle_timeout_secs: u64,
    ) -> anyhow::Result<Self> {
        let mut opt = sea_orm::ConnectOptions::new(url.to_string());
        opt.max_connections(max_connections)
            .connect_timeout(std::time::Duration::from_secs(connect_timeout_secs))
            .acquire_timeout(std::time::Duration::from_secs(acquire_timeout_secs))
            .idle_timeout(std::time::Duration::from_secs(idle_timeout_secs))
            .test_before_acquire(true)
            // 禁用 SQL 查询日志输出
            .sqlx_logging(false);

        let conn = Database::connect(opt).await?;

        Ok(Self { conn })
    }

    /// 获取数据库连接
    pub fn connection(&self) -> &DatabaseConnection {
        &self.conn
    }

    /// 获取 Arc 包装的数据库连接
    pub fn into_connection(self) -> Arc<DatabaseConnection> {
        Arc::new(self.conn)
    }
}

/// 应用状态，包含所有共享资源
#[derive(Clone)]
pub struct AppState {
    pub redis: Arc<crate::core::redis_component::RedisClient>,
    pub db: Arc<DatabaseConnection>,
    /// 并发限流组件（upload 场景暂未挂接口，留给真实文件上传场景使用）
    #[allow(dead_code)]
    pub rate_limiter: Arc<crate::core::rate_limit_component::RateLimiterComponent>,
    /// 文档预览业务配置（队列名/产物目录/签名密钥等）
    pub doc_config: Arc<crate::core::config_component::Doc>,
    /// 调用方签名认证配置（None = 不启用认证）
    pub auth: Option<Arc<crate::core::config_component::AuthConfig>>,
}

impl AppState {
    /// 创建新的应用状态
    pub fn new(
        redis: Arc<crate::core::redis_component::RedisClient>,
        db: Arc<DatabaseConnection>,
        rate_limiter: Arc<crate::core::rate_limit_component::RateLimiterComponent>,
        doc_config: Arc<crate::core::config_component::Doc>,
        auth: Option<Arc<crate::core::config_component::AuthConfig>>,
    ) -> Self {
        Self { redis, db, rate_limiter, doc_config, auth }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    #[ignore] // 需要真实的 MySQL 连接才能运行
    async fn test_mysql_db_component() {
        let url = "mysql://root:password@localhost:3306/test_db?timezone=%2B08%3A00";
        let client = DbComponent::new(url, 10, 8, 3, 8).await;
        assert!(client.is_ok());
    }

    #[tokio::test]
    async fn test_sqlite_db_component() {
        // SQLite 嵌入式，无需外部服务；mode=rwc 自动建库文件
        let dir = std::env::temp_dir().join("docview-db-component-test");
        std::fs::create_dir_all(&dir).unwrap();
        let url = format!("sqlite://{}/test.db?mode=rwc", dir.display());

        let client = DbComponent::new(&url, 5, 8, 3, 60).await;
        assert!(client.is_ok());

        // 连接可执行简单查询
        use sea_orm::ConnectionTrait;
        let conn = client.unwrap().into_connection();
        let executed = conn.execute_unprepared("SELECT 1").await;
        assert!(executed.is_ok());
    }
}
