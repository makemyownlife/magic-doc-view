//! 文档转码任务业务逻辑：创建（校验→入库→入队）与查询（DB+Redis 惰性同步）

use serde::{Deserialize, Serialize};
use std::sync::Arc;

use crate::core::config_component::Doc;
use crate::core::redis_component::RedisClient;
use crate::domain::result_enum::{
    CommonResult, ErrorCode, ErrorCodeConstants, doc_view_error_code_constants as doc_err,
};
use crate::repository::doc_task::{self, DocTaskRepository};
use crate::service::preview_sign_service;
use crate::service::url_validator::{self, UrlError};

/// 服务层错误：(错误码, 错误消息)，由 controller 转成 CommonResult
pub type SvcError = (i32, String);

type SvcResult<T> = Result<T, SvcError>;

/// 创建任务请求体
#[derive(Debug, Deserialize)]
pub struct CreateTaskRequest {
    /// 源文件 URL（http/https，扩展名须在白名单内）
    pub file_url: String,
    /// 可选，缺省从 URL 提取
    #[serde(default)]
    pub file_name: Option<String>,
}

/// 创建任务响应
#[derive(Debug, Serialize)]
pub struct CreateTaskData {
    pub task_id: String,
    pub status: String,
}

/// 查询任务响应
#[derive(Debug, Serialize)]
pub struct TaskStatusData {
    pub task_id: String,
    pub status: String,
    /// status=success 时签发的预览地址（带签名+过期）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub preview_url: Option<String>,
}

/// worker 状态回写 JSON（契约见 worker/component/status_component.py）
#[derive(Debug, Deserialize)]
struct WorkerStatus {
    status: String,
    #[serde(default)]
    preview_path: String,
    #[serde(default)]
    error_msg: String,
}

pub struct DocTaskService {
    repo: DocTaskRepository,
    redis: Arc<RedisClient>,
    doc: Arc<Doc>,
}

impl DocTaskService {
    pub fn new(repo: DocTaskRepository, redis: Arc<RedisClient>, doc: Arc<Doc>) -> Self {
        Self { repo, redis, doc }
    }

    /// 创建转码任务：URL 校验 → 入库(pending) → 入队
    ///
    /// 入队失败时把 DB 记录置为 failed（error_msg=入队失败）并返回 500。
    pub async fn create_task(&self, req: CreateTaskRequest) -> SvcResult<CreateTaskData> {
        // 1. URL 校验（含 SSRF 防护与扩展名白名单）
        let checked = url_validator::validate_with_dns(&req.file_url, &self.doc.allow_exts)
            .await
            .map_err(to_svc_error)?;

        // 2. 生成 task_id 并入库
        let task_id = uuid::Uuid::new_v4().simple().to_string();
        let now = crate::core::time_util::now_cn();
        let file_name = req.file_name.unwrap_or(checked.file_name);
        self.repo
            .insert(&task_id, req.file_url.trim(), &file_name, &checked.file_ext, &now)
            .await
            .map_err(|e| (ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, format!("任务入库失败: {e}")))?;

        // 3. 入队（payload 契约：改动需同步 worker/domain/task.py）
        let payload = serde_json::json!({
            "task_id": task_id,
            "source_url": req.file_url.trim(),
            "file_name": file_name,
            "file_ext": checked.file_ext,
            "created_at": now,
        });
        if let Err(e) = self.redis.rpush(&self.doc.transcode_queue, &payload.to_string()).await {
            let msg = format!("任务入队失败: {e}");
            log::error!("task_id={task_id} {msg}");
            // best-effort 置失败，失败只打日志（DB 不可用时不应掩盖入队错误本身）
            if let Err(e2) = self
                .repo
                .update_status(&task_id, doc_task::status::FAILED, "", &msg, &crate::core::time_util::now_cn())
                .await
            {
                log::error!("task_id={task_id} 入队失败后状态回写也失败: {e2}");
            }
            return Err((ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, msg));
        }

        Ok(CreateTaskData { task_id, status: doc_task::status::PENDING.to_string() })
    }

    /// 查询任务状态：DB 为主，非终态时读 Redis 补实时状态并惰性回写 DB
    pub async fn query_task(&self, task_id: &str) -> SvcResult<TaskStatusData> {
        let model = self.repo.get_by_task_id(task_id).await.map_err(|e| {
            (ErrorCodeConstants::INTERNAL_SERVER_ERROR.code, format!("任务查询失败: {e}"))
        })?;

        let model = match model {
            Some(m) => m,
            None => return Err((doc_err::DOC_NOT_FOUND.code, doc_err::DOC_NOT_FOUND.msg.to_string())),
        };

        let mut status = model.status.clone();
        let mut preview_path = model.preview_path.clone();
        let mut error_msg = model.error_msg.clone();

        // 非终态时读 worker 回写的实时状态（Redis 不可用/无记录时静默保持 DB 值）
        if status != doc_task::status::SUCCESS && status != doc_task::status::FAILED {
            let key = format!("{}{}", self.doc.task_status.key_prefix, task_id);
            if let Ok(Some(raw)) = self.redis.get_value(&key).await {
                if let Ok(worker_status) = serde_json::from_str::<WorkerStatus>(&raw) {
                    let terminal = worker_status.status == doc_task::status::SUCCESS
                        || worker_status.status == doc_task::status::FAILED;
                    if terminal {
                        status = worker_status.status;
                        preview_path = worker_status.preview_path;
                        error_msg = worker_status.error_msg;
                        // 惰性回写 DB（best-effort，失败只打日志）
                        if let Err(e) = self
                            .repo
                            .update_status(
                                task_id,
                                &status,
                                &preview_path,
                                &error_msg,
                                &crate::core::time_util::now_cn(),
                            )
                            .await
                        {
                            log::error!("task_id={task_id} Redis 终态回写 DB 失败: {e}");
                        }
                    }
                }
            }
        }

        // 任务失败统一走错误信封（code != 0，msg=失败原因），不再占用 data.error_msg：
        // 调用方按顶层 code 分支即可，与"任务不存在"等其它错误的处理路径一致。
        // 失败原因以 DB/worker 回写的 error_msg 为准，为空时退回常量默认文案。
        if status == doc_task::status::FAILED {
            let msg = if error_msg.is_empty() {
                doc_err::DOC_TRANSCODE_FAILED.msg.to_string()
            } else {
                error_msg
            };
            return Err((doc_err::DOC_TRANSCODE_FAILED.code, msg));
        }

        let preview_url = if status == doc_task::status::SUCCESS && !preview_path.is_empty() {
            Some(preview_sign_service::issue_preview_url(
                &self.doc.preview.sign_secret,
                task_id,
                self.doc.preview.url_ttl_secs,
            ))
        } else {
            None
        };

        Ok(TaskStatusData { task_id: task_id.to_string(), status, preview_url })
    }
}

/// URL 校验错误 → 服务层错误
fn to_svc_error(err: UrlError) -> SvcError {
    match &err {
        UrlError::Invalid(_) => (ErrorCodeConstants::BAD_REQUEST.code, err.message()),
        UrlError::UnsupportedFormat(_) => (doc_err::DOC_FORMAT_UNSUPPORTED.code, err.message()),
    }
}

/// 统一的服务层错误 → CommonResult（controller 使用）
pub fn to_common_result_error(code: i32, msg: String) -> CommonResult<()> {
    CommonResult::error(code, &msg)
}

/// 把 ErrorCode 常量转成带自定义消息的 SvcError
pub fn err_with(code: &ErrorCode, msg: &str) -> SvcError {
    (code.code, msg.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_worker_status_json_contract() {
        // 与 worker/infrastructure/status_component.py 字段对齐
        let raw = r#"{"task_id":"t-1","status":"success","preview_path":"t-1.pdf","error_code":0,"error_msg":"","finished_at":"2026-12-08 15:05:30"}"#;
        let parsed: WorkerStatus = serde_json::from_str(raw).unwrap();
        assert_eq!(parsed.status, "success");
        assert_eq!(parsed.preview_path, "t-1.pdf");

        let raw = r#"{"task_id":"t-2","status":"failed","error_code":1000700002,"error_msg":"文档格式不支持：exe"}"#;
        let parsed: WorkerStatus = serde_json::from_str(raw).unwrap();
        assert_eq!(parsed.status, "failed");
        assert_eq!(parsed.error_msg, "文档格式不支持：exe");
    }
}
