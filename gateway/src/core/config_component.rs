use serde::{Deserialize, Serialize};
use std::fs;

/// 应用配置
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct AppConfig {
    pub app: App,
    pub server: Server,
    pub redis: Redis,
    pub database: Database,
    pub rate_limit: RateLimit,
}

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct App {
    pub name: String,
    pub version: String,
    pub environment: String,
}

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct Server {
    pub host: String,
    pub port: u16,
}

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct Redis {
    #[serde(default = "default_redis_host")]
    pub host: String,
    #[serde(default = "default_redis_port")]
    pub port: u16,
    #[serde(default = "default_redis_database")]
    pub database: u8,
    pub password: Option<String>,
    #[serde(default = "default_redis_max_connections")]
    pub max_connections: u32,
    #[serde(default = "default_redis_min_connections")]
    pub min_connections: u32,
    #[serde(default = "default_redis_connection_timeout")]
    pub connection_timeout: u64,
}

fn default_redis_host() -> String {
    "127.0.0.1".to_string()
}

fn default_redis_port() -> u16 {
    6379
}

fn default_redis_database() -> u8 {
    0
}

fn default_redis_max_connections() -> u32 {
    50
}

fn default_redis_min_connections() -> u32 {
    5
}

fn default_redis_connection_timeout() -> u64 {
    5
}

impl Redis {
    /// 构建 Redis 连接 URL（包含连接池参数）
    pub fn build_url(&self) -> String {
        let base_url = match &self.password {
            Some(pwd) if !pwd.is_empty() => format!(
                "redis://:{}@{}:{}/{}",
                urlencoding::encode(pwd),
                self.host,
                self.port,
                self.database
            ),
            _ => format!("redis://{}:{}/{}", self.host, self.port, self.database),
        };

        // 添加连接池参数
        let pool_params = format!(
            "?pool.max_size={}&pool.min_idle={}&pool.connect_timeout={}",
            self.max_connections,
            self.min_connections,
            self.connection_timeout
        );

        format!("{}{}", base_url, pool_params)
    }
}

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct Database {
    pub mysql: MySql,
}

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct MySql {
    pub host: String,
    pub port: u16,
    pub username: String,
    pub password: String,
    pub database: String,
    #[serde(default = "default_timezone")]
    pub timezone: String,
    pub max_connections: u32,
    pub min_connections: u32,
    pub connect_timeout: u64,
    #[serde(default = "default_acquire_timeout")]
    pub acquire_timeout: u64,
    pub idle_timeout: u64,
}

fn default_acquire_timeout() -> u64 {
    3 // 默认 3 秒快速失败
}

const BEIJING_TIMEZONE_OFFSET: &str = "+08:00";

fn default_timezone() -> String {
    BEIJING_TIMEZONE_OFFSET.to_string()
}

impl MySql {
    /// 构建 MySQL 数据库连接 URL，并固定连接池中每条连接的会话时区。
    ///
    /// sqlx-mysql 会把 `timezone` 参数转换为连接初始化语句
    /// `SET time_zone = '<offset>'`。项目的 DATETIME 字段统一保存北京时间挂钟值，
    /// 因此必须显式使用 `+08:00`，避免 DEFAULT/ON UPDATE CURRENT_TIMESTAMP
    /// 继续沿用 sqlx 的默认 `+00:00`。
    pub fn build_url(&self) -> anyhow::Result<String> {
        let timezone = self.timezone.trim();
        validate_timezone(timezone)?;

        Ok(format!(
            "mysql://{}:{}@{}:{}/{}?timezone={}",
            self.username,
            self.password,
            self.host,
            self.port,
            self.database,
            urlencoding::encode(timezone)
        ))
    }
}

/// 数据库自动时间与 `now_cn()` 必须使用同一口径，不允许配置漂移。
fn validate_timezone(timezone: &str) -> anyhow::Result<()> {
    if timezone != BEIJING_TIMEZONE_OFFSET {
        anyhow::bail!(
            "MySQL timezone 必须与 now_cn() 保持一致，固定为 {BEIJING_TIMEZONE_OFFSET}，当前值: {timezone}"
        );
    }
    Ok(())
}

use std::collections::HashMap;

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct RateLimit {
    #[serde(default = "default_scenes")]
    pub scenes: HashMap<String, u32>,
}

fn default_scenes() -> HashMap<String, u32> {
    let mut map = HashMap::new();
    map.insert("upload".to_string(), 1);
    map
}

impl Default for RateLimit {
    fn default() -> Self {
        Self {
            scenes: default_scenes(),
        }
    }
}

impl AppConfig {
    /// 从配置文件加载配置
    pub fn from_file(path: &str) -> anyhow::Result<Self> {
        let content = fs::read_to_string(path)?;
        let config: AppConfig = serde_yaml::from_str(&content)?;
        Ok(config)
    }

    /// 从环境变量获取配置文件路径
    pub fn load() -> anyhow::Result<Self> {
        let config_path = std::env::var("CONFIG_PATH").unwrap_or_else(|_| "config.yaml".to_string());
        Self::from_file(&config_path)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_build_mysql_url() {
        let mysql = MySql {
            host: "localhost".to_string(),
            port: 3306,
            username: "root".to_string(),
            password: "ilxw".to_string(),
            database: "magic_doc_view".to_string(),
            timezone: "+08:00".to_string(),
            max_connections: 10,
            min_connections: 1,
            connect_timeout: 8,
            acquire_timeout: 3,
            idle_timeout: 8,
        };

        let url = mysql.build_url().unwrap();
        assert_eq!(
            url,
            "mysql://root:ilxw@localhost:3306/magic_doc_view?timezone=%2B08%3A00"
        );
    }

    #[test]
    fn test_build_mysql_url_rejects_invalid_timezone() {
        let mysql = MySql {
            host: "localhost".to_string(),
            port: 3306,
            username: "root".to_string(),
            password: "ilxw".to_string(),
            database: "magic_doc_view".to_string(),
            timezone: "Asia/Shanghai".to_string(),
            max_connections: 10,
            min_connections: 1,
            connect_timeout: 8,
            acquire_timeout: 3,
            idle_timeout: 8,
        };

        let error = mysql.build_url().unwrap_err();
        assert!(error.to_string().contains("固定为 +08:00"));
    }
}
