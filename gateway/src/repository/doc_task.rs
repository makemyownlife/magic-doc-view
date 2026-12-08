//! 文档转码任务表（doc_task）Entity + Repository
//!
//! 预览链路主表：gateway 创建任务时插入 pending 记并入队，worker 转码结果
//! 经 Redis 回传后由查询接口惰性回写终态。

use sea_orm::prelude::*;
use sea_orm::{ActiveModelTrait, ColumnTrait, DatabaseConnection, EntityTrait, QueryFilter, Set};
use std::sync::Arc;

// ========== Entity 定义 ==========
// sea-orm 钉 2.0.0-rc.35（Cargo.lock 中 sea-orm-macros 需同为 2.0.0-rc.35，
// 宏版本漂移到 2.0.4 会生成引用不存在 API 的代码），此处用经典 entity 写法

/// 文档转码任务表实体（doc_task）
#[derive(Clone, Debug, PartialEq, Eq, sea_orm::DeriveEntityModel)]
#[sea_orm(table_name = "doc_task")]
pub struct Model {
    #[sea_orm(primary_key)]
    pub id: i64,
    /// 业务主键（uuid v4），对外暴露、入队 payload 与状态 key 均用它
    #[sea_orm(unique)]
    pub task_id: String,
    /// 源文件 URL（worker 据此下载）
    pub source_url: String,
    /// 原始文件名（缺省从 URL 提取）
    pub file_name: String,
    /// 扩展名（小写，无点），如 docx / pdf
    pub file_ext: String,
    /// 状态机：pending → transcoding → success / failed
    pub status: String,
    /// 产物相对 output_dir 路径，固定 `{task_id}.pdf`（成功后回填）
    pub preview_path: String,
    /// 失败原因（成功/进行中为空串）
    pub error_msg: String,
    /// 北京时间挂钟（Rust 侧 now_cn() 写入）
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Copy, Clone, Debug, sea_orm::EnumIter, sea_orm::DeriveRelation)]
pub enum Relation {}

impl sea_orm::ActiveModelBehavior for ActiveModel {}

// 状态机常量（gateway 写 pending，worker 经 Redis 回传 transcoding/success/failed）
pub mod status {
    pub const PENDING: &str = "pending";
    pub const TRANSCODING: &str = "transcoding";
    pub const SUCCESS: &str = "success";
    pub const FAILED: &str = "failed";
}

// ========== Repository ==========

/// doc_task 数据访问层（service 层禁止直接操作 Entity，一律经此）
pub struct DocTaskRepository {
    db: Arc<DatabaseConnection>,
}

impl DocTaskRepository {
    pub fn new(db: Arc<DatabaseConnection>) -> Self {
        Self { db }
    }

    /// 插入 pending 任务记录，task_id 由调用方生成后传入
    ///
    /// # 参数
    /// - `task_id` / `source_url` / `file_name` / `file_ext`: 任务基础信息
    /// - `now`: 北京时间挂钟（`now_cn()`）
    ///
    /// # 返回
    /// 插入成功后的自增主键 id
    pub async fn insert(
        &self,
        task_id: &str,
        source_url: &str,
        file_name: &str,
        file_ext: &str,
        now: &str,
    ) -> anyhow::Result<i64> {
        let active = ActiveModel {
            task_id: Set(task_id.to_string()),
            source_url: Set(source_url.to_string()),
            file_name: Set(file_name.to_string()),
            file_ext: Set(file_ext.to_string()),
            status: Set(status::PENDING.to_string()),
            preview_path: Set(String::new()),
            error_msg: Set(String::new()),
            created_at: Set(now.to_string()),
            updated_at: Set(now.to_string()),
            ..Default::default()
        };
        let model = active.insert(self.db.as_ref()).await?;
        Ok(model.id)
    }

    /// 按 task_id 查询任务
    pub async fn get_by_task_id(&self, task_id: &str) -> anyhow::Result<Option<Model>> {
        let model = Entity::find()
            .filter(Column::TaskId.eq(task_id))
            .one(self.db.as_ref())
            .await?;
        Ok(model)
    }

    /// 更新任务状态与终态信息（时间戳由 Rust 侧写入）
    ///
    /// `preview_path` / `error_msg` 按传入值全量覆盖（进行中传空串即可）。
    pub async fn update_status(
        &self,
        task_id: &str,
        new_status: &str,
        preview_path: &str,
        error_msg: &str,
        now: &str,
    ) -> anyhow::Result<()> {
        let model = self
            .get_by_task_id(task_id)
            .await?
            .ok_or_else(|| anyhow::anyhow!("doc_task 不存在: {task_id}"))?;

        let mut active: ActiveModel = model.into();
        active.status = Set(new_status.to_string());
        active.preview_path = Set(preview_path.to_string());
        active.error_msg = Set(error_msg.to_string());
        active.updated_at = Set(now.to_string());
        active.update(self.db.as_ref()).await?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use sea_orm::Database;

    async fn test_repo() -> (DocTaskRepository, std::path::PathBuf) {
        let dir = std::env::temp_dir().join("docview-doc-task-repo-test");
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let db = Database::connect(format!("sqlite://{}/test.db?mode=rwc", dir.display()))
            .await
            .unwrap();
        crate::repository::schema::init_schema(&db, "sqlite").await.unwrap();
        (DocTaskRepository::new(Arc::new(db)), dir)
    }

    #[tokio::test]
    async fn test_insert_and_get() {
        let (repo, _dir) = test_repo().await;
        let id = repo
            .insert("t-1", "https://example.com/a.docx", "a.docx", "docx", "2026-12-08 12:00:00")
            .await
            .unwrap();
        assert!(id > 0);

        let model = repo.get_by_task_id("t-1").await.unwrap().unwrap();
        assert_eq!(model.status, status::PENDING);
        assert_eq!(model.file_ext, "docx");
        assert_eq!(model.preview_path, "");
    }

    #[tokio::test]
    async fn test_update_status() {
        let (repo, _dir) = test_repo().await;
        repo.insert("t-2", "https://example.com/a.pdf", "a.pdf", "pdf", "2026-12-08 12:00:00")
            .await
            .unwrap();

        repo.update_status("t-2", status::SUCCESS, "t-2.pdf", "", "2026-12-08 12:01:00")
            .await
            .unwrap();
        let model = repo.get_by_task_id("t-2").await.unwrap().unwrap();
        assert_eq!(model.status, status::SUCCESS);
        assert_eq!(model.preview_path, "t-2.pdf");
        assert_eq!(model.updated_at, "2026-12-08 12:01:00");

        // 不存在的 task_id 更新应报错
        assert!(repo
            .update_status("no-such", status::FAILED, "", "x", "2026-12-08 12:01:00")
            .await
            .is_err());
    }
}
