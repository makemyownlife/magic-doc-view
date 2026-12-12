//! 文档转码任务传输对象（controller ↔ service 的请求/响应结构）
//!
//! 参考 douyin-assistant 的 domain/xxx_dto.rs 布局：请求以 ReqDto 结尾、
//! 响应以 RespDto 结尾，serde 派生只挂在与线上格式相关的结构上。

use serde::{Deserialize, Serialize};

/// 创建转码任务请求体（POST /api/doc/tasks）
#[derive(Debug, Deserialize)]
pub struct CreateTaskReqDto {
    /// 源文件 URL（http/https，扩展名须在白名单内）
    pub file_url: String,
    /// 可选，缺省从 URL 提取
    #[serde(default)]
    pub file_name: Option<String>,
    /// 可选，true 时跳过复用强制重新转码（同 URL 文件原地更新后刷新用）
    #[serde(default)]
    pub force: bool,
}

/// 创建任务响应（命中复用时附带可选 preview_url）
#[derive(Debug, Serialize)]
pub struct CreateTaskRespDto {
    pub task_id: String,
    pub status: String,
    /// 命中已完成任务时直接签发的预览地址（带签名+过期）；新任务无此字段
    #[serde(skip_serializing_if = "Option::is_none")]
    pub preview_url: Option<String>,
}

/// 查询任务响应（GET /api/doc/tasks/{task_id}）
#[derive(Debug, Serialize)]
pub struct TaskStatusRespDto {
    pub task_id: String,
    pub status: String,
    /// status=success 时签发的预览地址（带签名+过期）
    #[serde(skip_serializing_if = "Option::is_none")]
    pub preview_url: Option<String>,
}
