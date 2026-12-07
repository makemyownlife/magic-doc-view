use sea_orm::{Database, DatabaseConnection};
use std::sync::Arc;

/// MySQL 数据库客户端
pub struct DbComponent {
    conn: DatabaseConnection,
}

impl DbComponent {
    /// 创建新的数据库客户端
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
    pub rate_limiter: Arc<crate::core::rate_limit_component::RateLimiterComponent>,
}

impl AppState {
    /// 创建新的应用状态
    pub fn new(
        redis: Arc<crate::core::redis_component::RedisClient>,
        db: Arc<DatabaseConnection>,
        rate_limiter: Arc<crate::core::rate_limit_component::RateLimiterComponent>,
    ) -> Self {
        Self { redis, db, rate_limiter }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    #[ignore] // 需要真实的数据库连接才能运行
    async fn test_db_component() {
        let url = "mysql://root:password@localhost:3306/test_db?timezone=%2B08%3A00";
        let client = DbComponent::new(url, 10, 8, 3, 8).await;
        assert!(client.is_ok());
    }
}
