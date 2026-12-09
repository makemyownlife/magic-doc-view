//! 文档转码任务表（doc_task）Entity + Repository
//!
//! 预览链路主表：gateway 创建任务时插入 pending 记并入队，worker 转码结果
//! 经 Redis 回传后由查询接口惰性回写终态。

use sea_orm::prelude::*;
use sea_orm::{
    ActiveModelTrait, ColumnTrait, Condition, DatabaseConnection, EntityTrait, QueryFilter,
    QueryOrder, QuerySelect, Set,
};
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
    /// 产物相对 output_dir 路径（成功后 worker 回写），仅作非空门禁与排查展示；
    /// 实际下发路径由 url_sha256 / task_id 推导（见 doc_task_service::artifact_name）
    pub preview_path: String,
    /// 失败原因（成功/进行中为空串）
    pub error_msg: String,
    /// 北京时间挂钟（Rust 侧 now_cn() 写入）
    pub created_at: String,
    pub updated_at: String,
    /// 源文件 URL 的 SHA-256（小写 hex，64 位，gateway 建任务时计算写入）：
    /// 转码结果复用的键、产物文件名；历史行 / 旧 gateway 写入的行无此值为空串
    pub url_sha256: String,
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

    /// 插入 pending 任务记录，task_id 与 url_sha256 由调用方计算后传入
    ///
    /// # 参数
    /// - `task_id` / `source_url` / `file_name` / `file_ext`: 任务基础信息
    /// - `url_sha256`: 源文件 URL 的 SHA-256（小写 hex，见 doc_task_service::url_sha256）
    /// - `now`: 北京时间挂钟（`now_cn()`）
    ///
    /// # 返回
    /// 插入成功后的自增主键 id
    pub async fn insert(
        &self,
        task_id: &str,
        url_sha256: &str,
        source_url: &str,
        file_name: &str,
        file_ext: &str,
        now: &str,
    ) -> anyhow::Result<i64> {
        let active = ActiveModel {
            task_id: Set(task_id.to_string()),
            url_sha256: Set(url_sha256.to_string()),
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

    /// 按 URL hash 找可复用的任务：success 不限龄；pending/transcoding 须
    /// `updated_at >= in_flight_since`（在途行的 updated_at 即入库时间，gateway
    /// 只回写终态，超龄在途任务多半是消息丢失的死任务，不再挂靠）
    ///
    /// 按 id 倒序取最新的若干条，由调用方逐条做 Redis 状态同步与产物存在性检查
    /// （`doc_task_service::find_reusable`）。
    pub async fn find_reusable_by_url_sha256(
        &self,
        url_sha256: &str,
        in_flight_since: &str,
    ) -> anyhow::Result<Vec<Model>> {
        let rows = Entity::find()
            .filter(Column::UrlSha256.eq(url_sha256))
            .filter(
                Condition::any()
                    .add(Column::Status.eq(status::SUCCESS))
                    .add(
                        Condition::all()
                            .add(Column::Status.is_in([status::PENDING, status::TRANSCODING]))
                            .add(Column::UpdatedAt.gte(in_flight_since)),
                    ),
            )
            .order_by_desc(Column::Id)
            .limit(8)
            .all(self.db.as_ref())
            .await?;
        Ok(rows)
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
        // 每个测试独立的临时目录，避免并行测试互相 remove_dir_all 踩坏连接
        let dir = std::env::temp_dir().join(format!(
            "docview-doc-task-repo-test-{}",
            uuid::Uuid::new_v4().simple()
        ));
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
        let sha = "a".repeat(64);
        let id = repo
            .insert("t-1", &sha, "https://example.com/a.docx", "a.docx", "docx", "2026-12-08 12:00:00")
            .await
            .unwrap();
        assert!(id > 0);

        let model = repo.get_by_task_id("t-1").await.unwrap().unwrap();
        assert_eq!(model.status, status::PENDING);
        assert_eq!(model.file_ext, "docx");
        assert_eq!(model.preview_path, "");
        assert_eq!(model.url_sha256, sha);
    }

    #[tokio::test]
    async fn test_update_status() {
        let (repo, _dir) = test_repo().await;
        repo.insert("t-2", "", "https://example.com/a.pdf", "a.pdf", "pdf", "2026-12-08 12:00:00")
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

    #[tokio::test]
    async fn test_find_reusable_by_url_sha256() {
        let (repo, _dir) = test_repo().await;
        let sha = "a".repeat(64);
        let old = "2026-12-08 10:00:00";
        let fresh = "2026-12-08 12:00:00";

        // 候选（按插入顺序 id 递增）：success 两条、新鲜 pending、过期 pending、
        // failed、其它 hash、空 hash（历史行形状）
        repo.insert("t-success", &sha, "u", "a.pdf", "pdf", old).await.unwrap();
        repo.update_status("t-success", status::SUCCESS, "x.pdf", "", old).await.unwrap();
        repo.insert("t-success-old", &sha, "u", "a.pdf", "pdf", old).await.unwrap();
        repo.update_status("t-success-old", status::SUCCESS, "x.pdf", "", old).await.unwrap();
        repo.insert("t-pending-fresh", &sha, "u", "a.pdf", "pdf", fresh).await.unwrap();
        repo.insert("t-pending-stale", &sha, "u", "a.pdf", "pdf", old).await.unwrap();
        repo.insert("t-failed", &sha, "u", "a.pdf", "pdf", fresh).await.unwrap();
        repo.update_status("t-failed", status::FAILED, "", "err", fresh).await.unwrap();
        repo.insert("t-other", &"b".repeat(64), "u", "a.pdf", "pdf", fresh).await.unwrap();
        repo.insert("t-legacy", "", "u", "a.pdf", "pdf", fresh).await.unwrap();

        let rows = repo.find_reusable_by_url_sha256(&sha, fresh).await.unwrap();
        let ids: Vec<String> = rows.iter().map(|m| m.task_id.clone()).collect();
        // 命中：success（不限龄）两条 + 新鲜 pending 一条；按 id 倒序
        assert_eq!(ids, vec!["t-pending-fresh", "t-success-old", "t-success"]);
    }
}
