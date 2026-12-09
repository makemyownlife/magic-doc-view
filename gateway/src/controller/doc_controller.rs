//! 文档预览相关接口
//!
//! - GET  /                     首页（?url= 一站式预览入口，前端驱动建任务+轮询）
//! - POST /api/doc/tasks        创建转码任务（限流 upload 场景）
//! - GET  /api/doc/tasks/{id}   查询任务状态（success 时返回签发的预览地址）
//! - GET  /preview/{id}         预览页（验签 → 内嵌 pdf.js 的 HTML）
//! - GET  /api/doc/files/{id}   PDF 流式下发（验签 → 读共享产物目录，支持 Range）

use axum::{
    Json,
    body::Body,
    extract::{ConnectInfo, Query, State},
    http::{HeaderMap, StatusCode, header},
    response::{Html, IntoResponse, Response},
};
use serde_json::json;
use std::collections::HashMap;
use std::net::SocketAddr;
use std::sync::Arc;

use crate::core::db_component::AppState;
use crate::domain::result_enum::{
    CommonResult, ErrorCodeConstants, doc_view_error_code_constants as doc_err,
};
use crate::repository::doc_task::DocTaskRepository;
use crate::service::doc_task_service::{CreateTaskRequest, DocTaskService, TaskStatusData};
use crate::service::preview_sign_service::{self, VerifyError};

/// 把模板中的 `{{STREAM_URL}}` 占位符替换为 PDF 流式地址
fn render_preview_html(template: &str, stream_url: &str) -> String {
    template.replace("{{STREAM_URL}}", stream_url)
}

/// 预览页模板路径：默认取进程 cwd 下的 static/preview.html（与 /static 静态路由同目录），
/// 可用环境变量 PREVIEW_TEMPLATE_PATH 覆盖。
///
/// 模板即前端构建产物：由 view/（Vue 3）构建后经 view/build.sh 拷入本地 gateway/static/，
/// 或由 allinone 镜像的 view-builder 阶段烤入。模板中必须保留 `{{STREAM_URL}}`
/// 占位符，由 handler 注入流式地址（见 view/index.html）。
fn preview_template_path() -> std::path::PathBuf {
    std::env::var_os("PREVIEW_TEMPLATE_PATH")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from("static/preview.html"))
}

/// 首页模板路径：默认取进程 cwd 下的 static/index.html（view 构建产物的首页入口），
/// 可用环境变量 HOME_TEMPLATE_PATH 覆盖。
fn home_template_path() -> std::path::PathBuf {
    std::env::var_os("HOME_TEMPLATE_PATH")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from("static/index.html"))
}

/// ========== 首页（?url= 一站式预览入口） ==========

/// GET / —— 返回首页（static/index.html，原样返回，无占位符替换）。
/// 首页由前端驱动：读 ?url= → 创建转码任务 → 轮询 → 跳转签发的 /preview 地址。
pub async fn home_page() -> Response {
    // 模板为运行时资源：allinone 镜像内置于 /app/gateway/static，本地开发需先构建
    // 前端（cd view && ./build.sh），现场也可用 HOME_TEMPLATE_PATH 指向自备模板
    let template_path = home_template_path();
    let template = match tokio::fs::read_to_string(&template_path).await {
        Ok(t) => t,
        Err(e) => {
            log::error!(
                "读取首页模板失败 path={} err={}",
                template_path.display(),
                e
            );
            return error_response(
                StatusCode::SERVICE_UNAVAILABLE,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.code,
                "首页前端产物缺失：请在 view/ 目录执行 ./build.sh（allinone 镜像已内置，无需构建）",
            );
        }
    };
    Html(template).into_response()
}

/// 统一错误响应：HTTP 状态码 + CommonResult JSON
fn error_response(status: StatusCode, code: i32, msg: &str) -> Response {
    (status, Json(CommonResult::<()>::error(code, msg))).into_response()
}

fn svc_error_response(code: i32, msg: String) -> Response {
    let status = if code == ErrorCodeConstants::BAD_REQUEST.code {
        StatusCode::BAD_REQUEST
    } else if code == doc_err::DOC_NOT_FOUND.code {
        StatusCode::NOT_FOUND
    } else if code == doc_err::DOC_FORMAT_UNSUPPORTED.code {
        StatusCode::BAD_REQUEST
    } else if code == doc_err::PREVIEW_URL_EXPIRED.code {
        StatusCode::FORBIDDEN
    } else {
        StatusCode::INTERNAL_SERVER_ERROR
    };
    error_response(status, code, &msg)
}

/// ========== 创建转码任务 ==========

pub async fn create_task(
    State(state): State<AppState>,
    ConnectInfo(addr): ConnectInfo<SocketAddr>,
    body: Result<Json<CreateTaskRequest>, axum::extract::rejection::JsonRejection>,
) -> Response {
    let service = make_service(&state);

    // 限流：并发计数器语义，acquire/release 必须成对（所有失败分支都要 release）
    let user_id = addr.ip().to_string();
    match state.rate_limiter.try_acquire("upload", &user_id).await {
        Ok(true) => {}
        Ok(false) => {
            return error_response(
                StatusCode::TOO_MANY_REQUESTS,
                ErrorCodeConstants::TOO_MANY_REQUESTS.code,
                ErrorCodeConstants::TOO_MANY_REQUESTS.msg,
            );
        }
        Err(e) => {
            log::error!("限流组件异常: {e}");
            return error_response(
                StatusCode::INTERNAL_SERVER_ERROR,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.code,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.msg,
            );
        }
    }

    let result = match body {
        Err(rej) => Err((
            ErrorCodeConstants::BAD_REQUEST.code,
            format!("请求体不合法: {rej}"),
        )),
        Ok(Json(req)) => service.create_task(CreateTaskRequest {
            file_url: req.file_url,
            file_name: req.file_name,
        })
        .await
        .map(|data| json!({ "task_id": data.task_id, "status": data.status })),
    };

    if let Err(e) = state.rate_limiter.release("upload", &user_id).await {
        log::error!("限流计数释放失败: {e}");
    }

    match result {
        Ok(data) => Json(CommonResult::success(data)).into_response(),
        Err((code, msg)) => svc_error_response(code, msg),
    }
}

/// ========== 查询任务状态 ==========

pub async fn query_task(
    State(state): State<AppState>,
    axum::extract::Path(task_id): axum::extract::Path<String>,
) -> Response {
    let service = make_service(&state);
    match service.query_task(&task_id).await {
        Ok(data) => Json(CommonResult::success(data)).into_response(),
        Err((code, msg)) => svc_error_response(code, msg),
    }
}

/// ========== 预览页 ==========

pub async fn preview_page(
    State(state): State<AppState>,
    axum::extract::Path(task_id): axum::extract::Path<String>,
    Query(params): Query<HashMap<String, String>>,
) -> Response {
    let (Some(expires), Some(sign_str)) = (params.get("expires"), params.get("sign")) else {
        return error_response(
            StatusCode::FORBIDDEN,
            ErrorCodeConstants::FORBIDDEN.code,
            "预览地址缺少签名参数",
        );
    };

    if let Err(e) = verify_sign(&state, &task_id, expires, sign_str) {
        return sign_error_response(e);
    }

    // 复用同一签名串拼流式地址（pdf.js 分片请求都带相同 expires+sign）
    let stream_url =
        format!("/api/doc/files/{task_id}?expires={expires}&sign={sign_str}");

    // 模板为运行时资源：allinone 镜像内置于 /app/gateway/static，本地开发需先构建
    // 前端（cd view && ./build.sh），现场也可用 PREVIEW_TEMPLATE_PATH 指向自备模板
    let template_path = preview_template_path();
    let template = match tokio::fs::read_to_string(&template_path).await {
        Ok(t) => t,
        Err(e) => {
            log::error!(
                "读取预览页模板失败 path={} err={}",
                template_path.display(),
                e
            );
            return error_response(
                StatusCode::SERVICE_UNAVAILABLE,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.code,
                "预览页前端产物缺失：请在 view/ 目录执行 ./build.sh（allinone 镜像已内置，无需构建）",
            );
        }
    };
    let html = render_preview_html(&template, &stream_url);
    Html(html).into_response()
}

/// ========== PDF 流式下发 ==========

pub async fn download_file(
    State(state): State<AppState>,
    axum::extract::Path(task_id): axum::extract::Path<String>,
    Query(params): Query<HashMap<String, String>>,
    headers: HeaderMap,
) -> Response {
    let (Some(expires), Some(sign_str)) = (params.get("expires"), params.get("sign")) else {
        return error_response(
            StatusCode::FORBIDDEN,
            ErrorCodeConstants::FORBIDDEN.code,
            "预览地址缺少签名参数",
        );
    };

    if let Err(e) = verify_sign(&state, &task_id, expires, sign_str) {
        return sign_error_response(e);
    }

    // 防路径穿越：task_id 只允许字母数字与连字符（uuid simple/hyphenated 均满足）
    if task_id.is_empty() || !task_id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-') {
        return error_response(
            StatusCode::BAD_REQUEST,
            ErrorCodeConstants::BAD_REQUEST.code,
            "task_id 不合法",
        );
    }

    let path = std::path::Path::new(&state.doc_config.output_dir)
        .join(format!("{task_id}.pdf"));
    let bytes = match tokio::fs::read(&path).await {
        Ok(b) => b,
        Err(_) => {
            return error_response(
                StatusCode::NOT_FOUND,
                doc_err::DOC_NOT_FOUND.code,
                doc_err::DOC_NOT_FOUND.msg,
            );
        }
    };
    let total = bytes.len() as u64;

    // Range 支持：单一区间 bytes=a-b（b 可省略），简化实现不处理多区间/后缀区间
    if let Some(range) = headers.get(header::RANGE).and_then(|v| v.to_str().ok()) {
        if let Some((start, end)) = parse_range(range, total) {
            let slice = &bytes[start as usize..=(end as usize)];
            let content_range = format!("bytes {start}-{end}/{total}");
            return (
                StatusCode::PARTIAL_CONTENT,
                [
                    (header::CONTENT_TYPE, "application/pdf"),
                    (header::ACCEPT_RANGES, "bytes"),
                    (header::CONTENT_LENGTH, &(end - start + 1).to_string()),
                    (
                        header::HeaderName::from_static("content-range"),
                        content_range.as_str(),
                    ),
                ],
                Body::from(slice.to_vec()),
            )
                .into_response();
        }
        // 区间不合法（越界等）按 RFC 返回 416
        return (
            StatusCode::RANGE_NOT_SATISFIABLE,
            [(
                header::HeaderName::from_static("content-range"),
                format!("bytes */{total}"),
            )],
        )
            .into_response();
    }

    // 整文件 200：准确 Content-Length（pdf.js 分片请求依赖，不能用 chunked）
    (
        StatusCode::OK,
        [
            (header::CONTENT_TYPE, "application/pdf"),
            (header::ACCEPT_RANGES, "bytes"),
            (header::CONTENT_LENGTH, &total.to_string()),
        ],
        Body::from(bytes),
    )
        .into_response()
}

// ========== 内部工具 ==========

fn make_service(state: &AppState) -> DocTaskService {
    DocTaskService::new(
        DocTaskRepository::new(state.db.clone()),
        state.redis.clone(),
        state.doc_config.clone(),
    )
}

fn verify_sign(state: &AppState, task_id: &str, expires: &str, sign_str: &str) -> Result<(), VerifyError> {
    let expires: u64 = expires.parse().unwrap_or(0);
    preview_sign_service::verify(&state.doc_config.preview.sign_secret, task_id, expires, sign_str)
}

fn sign_error_response(e: VerifyError) -> Response {
    match e {
        VerifyError::Expired => error_response(
            StatusCode::FORBIDDEN,
            doc_err::PREVIEW_URL_EXPIRED.code,
            doc_err::PREVIEW_URL_EXPIRED.msg,
        ),
        VerifyError::BadSignature => error_response(
            StatusCode::FORBIDDEN,
            ErrorCodeConstants::FORBIDDEN.code,
            "预览地址签名不合法",
        ),
    }
}

/// 解析单区间 Range 头，返回 (start, end)（含端）；越界返回 None
fn parse_range(range: &str, total: u64) -> Option<(u64, u64)> {
    let spec = range.strip_prefix("bytes=")?;
    let (start_s, end_s) = spec.split_once('-')?;
    let start: u64 = start_s.trim().parse().ok()?;
    if start >= total {
        return None;
    }
    let end = match end_s.trim() {
        "" => total - 1,
        e => e.parse::<u64>().ok().filter(|&e| e < total)?,
    };
    if end < start {
        return None;
    }
    Some((start, end))
}

// TaskStatusData 的序列化结构已在 service 层定义，此处引用保持编译期检查
#[allow(dead_code)]
fn _assert_serde(_: Arc<TaskStatusData>) {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_parse_range() {
        assert_eq!(parse_range("bytes=0-99", 1000), Some((0, 99)));
        assert_eq!(parse_range("bytes=100-", 1000), Some((100, 999)));
        assert_eq!(parse_range("bytes=999-", 1000), Some((999, 999)));
        // 越界 / 非法
        assert_eq!(parse_range("bytes=1000-", 1000), None);
        assert_eq!(parse_range("bytes=200-100", 1000), None);
        assert_eq!(parse_range("bytes=abc-", 1000), None);
        assert_eq!(parse_range("items=0-99", 1000), None);
    }

    #[test]
    fn test_render_preview_html_replaces_placeholder() {
        let html = render_preview_html("<a href=\"{{STREAM_URL}}\">x</a>", "/api/doc/files/t1?expires=1&sign=2");
        assert!(html.contains("/api/doc/files/t1?expires=1&sign=2"));
        assert!(!html.contains("{{STREAM_URL}}"));
    }

    #[test]
    fn test_preview_template_path_default() {
        // 未设置 PREVIEW_TEMPLATE_PATH 时取 cwd 下的 static/preview.html
        let path = preview_template_path();
        assert!(!path.as_os_str().is_empty());
    }
}
