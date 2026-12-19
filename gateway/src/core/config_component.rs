use serde::{Deserialize, Serialize};
use std::fs;

/// 应用配置
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct AppConfig {
    pub app: App,
    pub server: Server,
    pub redis: Redis,
    #[serde(default)]
    pub database: Database,
    pub rate_limit: RateLimit,
    /// 文档预览业务配置（整段省略时全默认值）
    #[serde(default)]
    pub doc: Doc,
    /// 调用方签名认证（douyin-assistant 同款三头：clientId/timestamp/signature）。
    /// 整段省略 = 不启用认证（既有调用方不受影响）
    #[serde(default)]
    pub auth: Option<AuthConfig>,
}

/// 调用方签名认证配置
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct AuthConfig {
    pub client_id: String,
    pub client_secret: String,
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

/// 数据库配置
///
/// 默认 SQLite（嵌入式，零外部依赖）；`driver` 切换到 mysql 时必须补全 `mysql` 配置。
/// 两种驱动共用 Sea-ORM 的 `DatabaseConnection`，上层代码无感知。
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct Database {
    /// 数据库驱动：sqlite（默认）/ mysql
    #[serde(default = "default_database_driver")]
    pub driver: String,
    /// SQLite 配置（driver=sqlite 时生效；全部字段有默认值，可整段省略）
    #[serde(default = "default_sqlite_config")]
    pub sqlite: Sqlite,
    /// MySQL 配置（driver=mysql 时必填）
    #[serde(default)]
    pub mysql: Option<MySql>,
}

/// 整段省略 database 时也默认 SQLite（driver 不能是空字符串，故手动实现）
impl Default for Database {
    fn default() -> Self {
        Database {
            driver: default_database_driver(),
            sqlite: default_sqlite_config(),
            mysql: None,
        }
    }
}

fn default_database_driver() -> String {
    "sqlite".to_string()
}

fn default_sqlite_config() -> Sqlite {
    Sqlite::default()
}

impl Database {
    /// 按当前 driver 构建数据库连接 URL
    pub fn build_url(&self) -> anyhow::Result<String> {
        match self.driver.as_str() {
            "sqlite" => self.sqlite.build_url(),
            "mysql" => self
                .mysql
                .as_ref()
                .ok_or_else(|| {
                    anyhow::anyhow!("database.driver=mysql 但缺少 database.mysql 配置")
                })?
                .build_url(),
            other => anyhow::bail!("不支持的 database.driver: {other}（可选: sqlite / mysql）"),
        }
    }

    /// 当前驱动的连接池参数：(max_connections, connect_timeout, acquire_timeout, idle_timeout)
    pub fn pool_config(&self) -> (u32, u64, u64, u64) {
        match self.driver.as_str() {
            "sqlite" => (
                self.sqlite.max_connections,
                self.sqlite.connect_timeout,
                self.sqlite.acquire_timeout,
                self.sqlite.idle_timeout,
            ),
            // driver=mysql 但缺配置时此处给 0，最终由 build_url 报错拦截
            _ => {
                let mysql = self.mysql.as_ref();
                (
                    mysql.map(|m| m.max_connections).unwrap_or(0),
                    mysql.map(|m| m.connect_timeout).unwrap_or(0),
                    mysql.map(|m| m.acquire_timeout).unwrap_or(0),
                    mysql.map(|m| m.idle_timeout).unwrap_or(0),
                )
            }
        }
    }
}

#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct Sqlite {
    /// 数据库文件路径（父目录不存在时自动创建）
    #[serde(default = "default_sqlite_path")]
    pub path: String,
    #[serde(default = "default_sqlite_max_connections")]
    pub max_connections: u32,
    pub connect_timeout: u64,
    pub acquire_timeout: u64,
    pub idle_timeout: u64,
}

fn default_sqlite_path() -> String {
    "data/docview.db".to_string()
}

fn default_sqlite_max_connections() -> u32 {
    10
}

impl Default for Sqlite {
    fn default() -> Self {
        Sqlite {
            path: default_sqlite_path(),
            max_connections: default_sqlite_max_connections(),
            connect_timeout: 8,
            acquire_timeout: 3,
            idle_timeout: 60,
        }
    }
}

impl Sqlite {
    /// 构建 SQLite 连接 URL。
    ///
    /// `mode=rwc` 表示文件不存在时自动创建；sqlx 不会创建父目录，这里先建好。
    /// SQLite 没有会话时区概念，时间口径由 Rust 侧 `now_cn()` 生成后写入保证。
    pub fn build_url(&self) -> anyhow::Result<String> {
        if let Some(parent) = std::path::Path::new(&self.path).parent() {
            if !parent.as_os_str().is_empty() {
                std::fs::create_dir_all(parent)?;
            }
        }
        Ok(format!("sqlite://{}?mode=rwc", self.path))
    }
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

/// 文档预览业务配置
///
/// 与 worker 侧 `transcode` 配置段（status key / 队列名）保持同一契约，
/// 改动任一侧需同步另一侧并在两端 README 登记。
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct Doc {
    /// 转码任务队列名（gateway RPUSH → worker BLPOP）
    #[serde(default = "default_doc_transcode_queue")]
    pub transcode_queue: String,
    /// 转码产物目录（与 worker 共享；gateway 按 url_sha256/task_id 推导文件名后下发）
    #[serde(default = "default_doc_output_dir")]
    pub output_dir: String,
    /// 允许的源文件扩展名（小写，无点）
    #[serde(default = "default_doc_allow_exts")]
    pub allow_exts: Vec<String>,
    /// 直通模式（作用范围 PDF/OFD/XLSX）：proxy（默认，gateway 流式反代源 URL）|
    /// redirect（302 跳源 URL）| off（也走正常转码队列）。直通开启时任务不入队，
    /// 创建即 success；xlsx 由前端 Luckysheet 渲染原文件，off 时回落转码链路
    #[serde(default = "default_doc_pdf_passthrough")]
    pub pdf_passthrough: String,
    /// 预览地址签发配置
    #[serde(default)]
    pub preview: DocPreview,
    /// worker 状态回写 key 配置（读侧仅作提示，写入侧在 worker）
    #[serde(default)]
    pub task_status: DocTaskStatus,
    /// 转码结果复用配置（按 URL SHA-256 去重）
    #[serde(default)]
    pub reuse: DocReuse,
}

impl Default for Doc {
    fn default() -> Self {
        Doc {
            transcode_queue: default_doc_transcode_queue(),
            output_dir: default_doc_output_dir(),
            allow_exts: default_doc_allow_exts(),
            pdf_passthrough: default_doc_pdf_passthrough(),
            preview: DocPreview::default(),
            task_status: DocTaskStatus::default(),
            reuse: DocReuse::default(),
        }
    }
}

fn default_doc_transcode_queue() -> String {
    "docview:transcode:queue".to_string()
}

fn default_doc_output_dir() -> String {
    "data/preview".to_string()
}

fn default_doc_allow_exts() -> Vec<String> {
    ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "wps", "et", "dps", "ofd"]
        .iter()
        .map(|s| s.to_string())
        .collect()
}

fn default_doc_pdf_passthrough() -> String {
    // proxy：gateway 反代源 URL，浏览器只见本服务地址，源站无需 CORS（redirect 模式必需）
    "proxy".to_string()
}

/// 预览地址签名配置
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct DocPreview {
    /// HMAC-SHA256 签名密钥
    #[serde(default = "default_preview_sign_secret")]
    pub sign_secret: String,
    /// 预览地址有效期（秒）
    #[serde(default = "default_preview_url_ttl")]
    pub url_ttl_secs: u64,
}

impl Default for DocPreview {
    fn default() -> Self {
        DocPreview {
            sign_secret: default_preview_sign_secret(),
            url_ttl_secs: default_preview_url_ttl(),
        }
    }
}

fn default_preview_sign_secret() -> String {
    "dev-only-secret-change-me".to_string()
}

fn default_preview_url_ttl() -> u64 {
    3600
}

/// worker 状态回写 key 配置（契约见 worker/config.yaml transcode 段）
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct DocTaskStatus {
    /// 状态 key 前缀：`{prefix}{task_id}`
    #[serde(default = "default_status_key_prefix")]
    pub key_prefix: String,
    /// 状态 TTL（秒；读侧仅作提示，实际以 worker 写入侧为准）
    #[serde(default = "default_status_ttl")]
    pub ttl_secs: u64,
}

impl Default for DocTaskStatus {
    fn default() -> Self {
        DocTaskStatus {
            key_prefix: default_status_key_prefix(),
            ttl_secs: default_status_ttl(),
        }
    }
}

fn default_status_key_prefix() -> String {
    "docview:task:".to_string()
}

fn default_status_ttl() -> u64 {
    604_800 // 7 天
}

/// 转码结果复用配置（按 URL SHA-256 去重）
#[derive(Debug, Serialize, Deserialize, Clone)]
pub struct DocReuse {
    /// 在途任务（pending/transcoding）参与复用的最大年龄（秒）：
    /// 超龄视为死任务（如 worker 丢消息）不再挂靠。须大于单任务最坏耗时
    /// （下载 60s + 排队 60s + 转码 300s = 420s），远小于状态 TTL（604800s）
    #[serde(default = "default_reuse_in_flight_ttl")]
    pub in_flight_ttl_secs: u64,
}

impl Default for DocReuse {
    fn default() -> Self {
        DocReuse { in_flight_ttl_secs: default_reuse_in_flight_ttl() }
    }
}

fn default_reuse_in_flight_ttl() -> u64 {
    1800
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

    fn sample_mysql() -> MySql {
        MySql {
            host: "localhost".to_string(),
            port: 3306,
            username: "root".to_string(),
            password: "ilxw".to_string(),
            database: "magic_doc_view".to_string(),
            timezone: "+08:00".to_string(),
            max_connections: 50,
            min_connections: 1,
            connect_timeout: 8,
            acquire_timeout: 3,
            idle_timeout: 8,
        }
    }

    #[test]
    fn test_sqlite_build_url_creates_parent_dir() {
        let base = std::env::temp_dir().join("docview-config-test");
        let path = base.join("nested/sub/test.db");
        let sqlite = Sqlite {
            path: path.to_string_lossy().to_string(),
            ..Sqlite::default()
        };

        // 清掉历史运行残留，保证父目录从"不存在"开始
        let _ = std::fs::remove_dir_all(&base);
        assert!(!path.parent().unwrap().exists());
        let url = sqlite.build_url().unwrap();
        assert!(url.ends_with("?mode=rwc"));
        assert!(url.starts_with("sqlite://"));
        assert!(path.parent().unwrap().exists());
    }

    #[test]
    fn test_database_driver_dispatch() {
        let mut db = Database {
            driver: "sqlite".to_string(),
            sqlite: Sqlite::default(),
            mysql: Some(sample_mysql()),
        };
        assert!(db.build_url().unwrap().starts_with("sqlite://"));

        db.driver = "mysql".to_string();
        assert!(db.build_url().unwrap().starts_with("mysql://"));

        // 不支持的 driver 快速失败
        db.driver = "oracle".to_string();
        let error = db.build_url().unwrap_err();
        assert!(error.to_string().contains("不支持的 database.driver"));

        // driver=mysql 但缺少 mysql 配置时快速失败
        db.driver = "mysql".to_string();
        db.mysql = None;
        let error = db.build_url().unwrap_err();
        assert!(error.to_string().contains("缺少 database.mysql"));
    }

    #[test]
    fn test_default_driver_is_sqlite() {
        // 配置文件里完全省略 database 段时，默认走 SQLite 且全部字段有默认值
        let config: AppConfig = serde_yaml::from_str("app: {name: t, version: \"0\", environment: dev}\nserver: {host: \"0.0.0.0\", port: 1}\nredis: {password: null}\nrate_limit: {}").unwrap();
        assert_eq!(config.database.driver, "sqlite");
        assert_eq!(config.database.sqlite.path, "data/docview.db");
        assert!(config.database.build_url().unwrap().starts_with("sqlite://"));
    }

    #[test]
    fn test_doc_config_defaults() {
        // 整段省略 doc 时全默认值
        let config: AppConfig = serde_yaml::from_str("app: {name: t, version: \"0\", environment: dev}\nserver: {host: \"0.0.0.0\", port: 1}\nredis: {password: null}\nrate_limit: {}").unwrap();
        assert_eq!(config.doc.transcode_queue, "docview:transcode:queue");
        assert_eq!(config.doc.output_dir, "data/preview");
        assert!(config.doc.allow_exts.contains(&"docx".to_string()));
        assert_eq!(config.doc.preview.url_ttl_secs, 3600);
        assert_eq!(config.doc.task_status.key_prefix, "docview:task:");
        assert_eq!(config.doc.task_status.ttl_secs, 604_800);

        // 部分覆盖：只给 output_dir，其余仍取默认
        let config: AppConfig = serde_yaml::from_str("app: {name: t, version: \"0\", environment: dev}\nserver: {host: \"0.0.0.0\", port: 1}\nredis: {password: null}\nrate_limit: {}\ndoc: {output_dir: \"/tmp/preview\"}").unwrap();
        assert_eq!(config.doc.output_dir, "/tmp/preview");
        assert_eq!(config.doc.transcode_queue, "docview:transcode:queue");
    }
}
