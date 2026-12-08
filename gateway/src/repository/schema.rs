//! 数据库 Schema 初始化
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

use sea_orm::{ConnectionTrait, DatabaseConnection};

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
        updated_at TEXT NOT NULL
    )",
];

/// MySQL 方言 DDL（CREATE TABLE IF NOT EXISTS ...），与 SQLITE_DDL 表结构等价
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
        updated_at DATETIME NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4",
];

/// 启动时初始化表结构；DDL 为空时仅校验 driver 合法性
pub async fn init_schema(db: &DatabaseConnection, driver: &str) -> anyhow::Result<()> {
    let statements = match driver {
        "sqlite" => SQLITE_DDL,
        "mysql" => MYSQL_DDL,
        other => anyhow::bail!("不支持的 database.driver: {other}（可选: sqlite / mysql）"),
    };

    for stmt in statements {
        db.execute_unprepared(stmt).await?;
    }

    log::info!(
        "Schema 初始化完成 (driver: {}, {} 条 DDL)",
        driver,
        statements.len()
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use sea_orm::{Database, DbErr};

    async fn sqlite_test_conn() -> Result<DatabaseConnection, DbErr> {
        let dir = std::env::temp_dir().join("docview-schema-test");
        // 清掉历史运行残留（库文件持久，重复插入会撞 UNIQUE）
        let _ = std::fs::remove_dir_all(&dir);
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
}
