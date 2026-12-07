//! 数据库 Schema 初始化
//!
//! SQLite 嵌入式没有外部建表环节，网关启动时执行 `CREATE TABLE IF NOT EXISTS`；
//! MySQL 复用同一入口，DDL 按方言各自维护，表结构保持等价。
//!
//! 双方言规范（保证 sqlite / mysql 之间可无痛迁移）：
//! - 主键用 `INTEGER PRIMARY KEY AUTOINCREMENT`（勿用 MySQL 专有 `AUTO_INCREMENT`）
//! - 时间戳一律由 Rust 侧 `now_cn()` 生成后写入，禁止依赖数据库
//!   `DEFAULT CURRENT_TIMESTAMP` / `ON UPDATE`（SQLite 无会话时区，两边口径不一致）
//! - 只用双方言都支持的类型：`INTEGER` / `TEXT`（MySQL 侧可用 `VARCHAR`/`BIGINT` 对应）

use sea_orm::{ConnectionTrait, DatabaseConnection};

/// SQLite 方言 DDL（CREATE TABLE IF NOT EXISTS ...）
const SQLITE_DDL: &[&str] = &[
    // TODO: 按模块补充（如文档表、预览记录表等）
];

/// MySQL 方言 DDL（CREATE TABLE IF NOT EXISTS ...），与 SQLITE_DDL 表结构等价
const MYSQL_DDL: &[&str] = &[
    // TODO: 按模块补充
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
    async fn test_init_schema_rejects_unknown_driver() {
        let db = sqlite_test_conn().await.unwrap();
        let err = init_schema(&db, "oracle").await.unwrap_err();
        assert!(err.to_string().contains("不支持的 database.driver"));
    }
}
