//! 数据库 Schema 初始化与旧库迁移
//!
//! SQLite 嵌入式没有外部建表环节，网关启动时执行 `CREATE TABLE IF NOT EXISTS`；
//! MySQL 复用同一入口，DDL 按方言各自维护，表结构保持等价。
//!
//! 双方言规范（保证 sqlite / mysql 之间可无痛迁移）：
//! - 主键自增：SQLite 用 `INTEGER PRIMARY KEY AUTOINCREMENT`，MySQL 用
//!   `BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY`（MySQL 无 AUTOINCREMENT 语法，
//!   两边语义等价；其余字段类型保持等价）
//! - 时间戳一律由 Rust 侧 `now_cn()` 生成后写入，禁止依赖数据库
//!   `DEFAULT CURRENT_TIMESTAMP` / `ON UPDATE`（SQLite 无会话时区，两边口径不一致）
//! - 只用双方言都支持的类型：`INTEGER` / `TEXT`（MySQL 侧可用 `VARCHAR`/`BIGINT` 对应）
//!
//! 迁移规范：`CREATE TABLE IF NOT EXISTS` 对已存在的表不生效，所以新增列要同时
//! 1) 加进下方 CREATE TABLE DDL（新库）；2) 在 `migrate_legacy_columns` 补一段
//! 幂等 ALTER（旧库，`column_exists` 判断缺列才执行）。

use sea_orm::{ConnectionTrait, DatabaseConnection, DbBackend, Statement};

/// SQLite 方言 DDL（CREATE TABLE IF NOT EXISTS ...）
const SQLITE_DDL: &[&str] = &[
    // 文档转码任务表（预览链路主表）
    "CREATE TABLE IF NOT EXISTS doc_task (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL UNIQUE,
        source_url TEXT NOT NULL,
        file_name TEXT NOT NULL DEFAULT '',
        file_ext TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        preview_path TEXT NOT NULL DEFAULT '',
        error_msg TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        url_sha256 TEXT NOT NULL DEFAULT ''
    )",
];

/// MySQL 方言 DDL（CREATE TABLE IF NOT EXISTS ...），与 SQLITE_DDL 表结构等价。
/// MySQL 没有 `CREATE INDEX IF NOT EXISTS`，复用查找用的索引随建表一并创建。
const MYSQL_DDL: &[&str] = &[
    "CREATE TABLE IF NOT EXISTS doc_task (
        id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        task_id VARCHAR(64) NOT NULL UNIQUE,
        source_url TEXT NOT NULL,
        file_name VARCHAR(512) NOT NULL DEFAULT '',
        file_ext VARCHAR(16) NOT NULL DEFAULT '',
        status VARCHAR(16) NOT NULL DEFAULT 'pending',
        preview_path VARCHAR(512) NOT NULL DEFAULT '',
        error_msg TEXT NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL,
        url_sha256 VARCHAR(64) NOT NULL DEFAULT '',
        INDEX idx_doc_task_url_sha256 (url_sha256)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
];

/// SQLite 补索引：依赖列已存在，放在迁移之后执行（MySQL 的索引随建表/补列创建）
const SQLITE_INDEX_DDL: &[&str] = &[
    "CREATE INDEX IF NOT EXISTS idx_doc_task_url_sha256 ON doc_task(url_sha256)",
];

/// 启动时初始化表结构：建表 → 旧库幂等补列 → 补索引；DDL 为空时仅校验 driver 合法性
pub async fn init_schema(db: &DatabaseConnection, driver: &str) -> anyhow::Result<()> {
    let statements = match driver {
        "sqlite" => SQLITE_DDL,
        "mysql" => MYSQL_DDL,
        other => anyhow::bail!("不支持的 database.driver: {other}（可选: sqlite / mysql）"),
    };

    for stmt in statements {
        db.execute_unprepared(stmt).await?;
    }

    migrate_legacy_columns(db).await?;

    if driver == "sqlite" {
        for stmt in SQLITE_INDEX_DDL {
            db.execute_unprepared(stmt).await?;
        }
    }

    log::info!(
        "Schema 初始化完成 (driver: {}, {} 条 DDL)",
        driver,
        statements.len()
    );
    Ok(())
}

/// 旧库幂等迁移：已存在的表不会被执行 CREATE TABLE，缺列在这里补齐
async fn migrate_legacy_columns(db: &DatabaseConnection) -> anyhow::Result<()> {
    if column_exists(db, "doc_task", "url_sha256").await? {
        return Ok(());
    }
    // MySQL 无 CREATE INDEX IF NOT EXISTS，索引必须与补列写在同一条 ALTER 里
    let sql = match db.get_database_backend() {
        DbBackend::MySql => {
            "ALTER TABLE doc_task \
             ADD COLUMN url_sha256 VARCHAR(64) NOT NULL DEFAULT '', \
             ADD INDEX idx_doc_task_url_sha256 (url_sha256)"
        }
        _ => "ALTER TABLE doc_task ADD COLUMN url_sha256 TEXT NOT NULL DEFAULT ''",
    };
    log::info!("doc_task 缺少 url_sha256 列，执行旧库迁移（补列 + 索引）");
    db.execute_unprepared(sql).await?;
    Ok(())
}

/// 判断表中是否存在某列（sqlite 查 PRAGMA，mysql 查 information_schema）
async fn column_exists(db: &DatabaseConnection, table: &str, column: &str) -> anyhow::Result<bool> {
    let backend = db.get_database_backend();
    let sql = match backend {
        DbBackend::MySql => format!(
            "SELECT COUNT(*) AS cnt FROM information_schema.COLUMNS \
             WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '{table}' AND COLUMN_NAME = '{column}'"
        ),
        _ => format!("PRAGMA table_info({table})"),
    };
    let rows = db
        .query_all_raw(Statement::from_string(backend, sql))
        .await?;
    if backend == DbBackend::MySql {
        let cnt: i64 = rows
            .first()
            .map(|r| r.try_get("", "cnt"))
            .transpose()?
            .unwrap_or(0);
        Ok(cnt > 0)
    } else {
        for row in rows {
            let name: String = row.try_get("", "name")?;
            if name == column {
                return Ok(true);
            }
        }
        Ok(false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use sea_orm::{Database, DbErr};

    async fn sqlite_test_conn() -> Result<DatabaseConnection, DbErr> {
        // 每个测试独立的临时目录：并行测试共用同一目录会互相 remove_dir_all，
        // 把对方已打开的连接踩成 unable to open database file
        let dir = std::env::temp_dir()
            .join(format!("docview-schema-test-{}", uuid::Uuid::new_v4().simple()));
        std::fs::create_dir_all(&dir).unwrap();
        Database::connect(format!(
            "sqlite://{}/test.db?mode=rwc",
            dir.display()
        ))
        .await
    }

    #[tokio::test]
    async fn test_init_schema_sqlite() {
        let db = sqlite_test_conn().await.unwrap();
        // DDL 为空也应成功，并校验 driver
        init_schema(&db, "sqlite").await.unwrap();
    }

    #[tokio::test]
    async fn test_init_schema_creates_doc_task() {
        let db = sqlite_test_conn().await.unwrap();
        init_schema(&db, "sqlite").await.unwrap();

        // 建表后插入一行，验证列名与约束（时间戳由 Rust 侧写入，非 DB 默认值）
        db.execute_unprepared(
            "INSERT INTO doc_task (task_id, source_url, file_name, file_ext, status, preview_path, error_msg, created_at, updated_at)
             VALUES ('t-1', 'https://example.com/a.docx', 'a.docx', 'docx', 'pending', '', '', '2026-12-08 12:00:00', '2026-12-08 12:00:00')",
        ).await.unwrap();

        // 用 Entity 查询验证列名与约束可用（sea_orm rc.35 无 Select::count，find_all 判数）
        use crate::repository::doc_task::{self, Entity as DocTask};
        use sea_orm::{ColumnTrait, EntityTrait, QueryFilter};
        let rows: Vec<doc_task::Model> = DocTask::find()
            .filter(doc_task::Column::TaskId.eq("t-1"))
            .all(&db)
            .await
            .unwrap();
        assert_eq!(rows.len(), 1);
    }

    #[tokio::test]
    async fn test_init_schema_rejects_unknown_driver() {
        let db = sqlite_test_conn().await.unwrap();
        let err = init_schema(&db, "oracle").await.unwrap_err();
        assert!(err.to_string().contains("不支持的 database.driver"));
    }

    #[tokio::test]
    async fn test_init_schema_migrates_legacy_table() {
        let db = sqlite_test_conn().await.unwrap();
        // 旧形状的表（没有 url_sha256 列），插入一行历史数据
        db.execute_unprepared(
            "CREATE TABLE doc_task (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL UNIQUE,
                source_url TEXT NOT NULL,
                file_name TEXT NOT NULL DEFAULT '',
                file_ext TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                preview_path TEXT NOT NULL DEFAULT '',
                error_msg TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )",
        )
        .await
        .unwrap();
        db.execute_unprepared(
            "INSERT INTO doc_task (task_id, source_url, file_name, file_ext, status, preview_path, error_msg, created_at, updated_at)
             VALUES ('t-legacy', 'https://example.com/legacy.pdf', 'legacy.pdf', 'pdf', 'success', 't-legacy.pdf', '', '2026-12-01 12:00:00', '2026-12-01 12:00:00')",
        )
        .await
        .unwrap();

        // init_schema 幂等补列 + 建索引，历史行保留
        init_schema(&db, "sqlite").await.unwrap();
        assert!(column_exists(&db, "doc_task", "url_sha256").await.unwrap());

        let idx_rows = db
            .query_all_raw(Statement::from_string(
                DbBackend::Sqlite,
                "PRAGMA index_list(doc_task)",
            ))
            .await
            .unwrap();
        let has_idx = idx_rows.iter().any(|r| {
            r.try_get::<String>("", "name")
                .map(|n| n == "idx_doc_task_url_sha256")
                .unwrap_or(false)
        });
        assert!(has_idx, "应创建 idx_doc_task_url_sha256 索引");

        // 旧行读出 url_sha256 为默认空串（Entity 查询验证新列可读）
        use crate::repository::doc_task::{self, Entity as DocTask};
        use sea_orm::EntityTrait;
        let rows: Vec<doc_task::Model> = DocTask::find().all(&db).await.unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].url_sha256, "");

        // 重复执行幂等
        init_schema(&db, "sqlite").await.unwrap();
    }
}
