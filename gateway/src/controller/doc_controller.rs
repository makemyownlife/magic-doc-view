//! 文档预览相关接口
//!
//! - GET  /                     首页（?url= 一站式预览入口，前端驱动建任务+轮询）
//! - POST /api/doc/tasks        创建转码任务（同 URL 命中复用时附带 preview_url；upload 并发限流暂不启用）
//! - GET  /api/doc/tasks/{id}   查询任务状态（success 时返回签发的预览地址）
//! - GET  /preview/{id}         预览页（验签 → 原样返回 view 构建的 Vue 预览页，页面自行拼流式地址）
//! - GET  /api/doc/files/{id}   PDF 流式下发（验签 → 按任务解析产物路径，支持 Range）

use axum::{
    Json,
    body::Body,
    extract::{Query, State},
    http::{HeaderMap, StatusCode, header},
    response::{Html, IntoResponse, Response},
};
use std::collections::HashMap;
use std::sync::Arc;

use crate::core::db_component::AppState;
use crate::domain::result_enum::{
    CommonResult, ErrorCodeConstants, doc_view_error_code_constants as doc_err,
};
use crate::repository::doc_task::DocTaskRepository;
use crate::service::doc_task_service::{CreateTaskRequest, DocTaskService, TaskStatusData};
use crate::service::preview_sign_service::{self, VerifyError};

/// 预览页模板路径：默认取进程 cwd 下的 static/preview.html（与 /static 静态路由同目录），
/// 可用环境变量 PREVIEW_TEMPLATE_PATH 覆盖。
///
/// 模板即前端构建产物：由 view/（Vue 3）构建后经 view/build.sh 拷入本地 gateway/static/，
/// 或由 allinone 镜像的 view-builder 阶段烤入。页面原样返回（不做任何服务端注入），
/// 预览页自己从 URL 解析 task_id 与签名参数并拼流式地址（见 view/src/preview.ts）。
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

/// ========== 预览页（一站式入口） ==========

/// GET /preview.html —— 返回预览页模板（static/preview.html，与 /preview/{task_id} 同一份）。
///
/// 供业务系统拼一站式预览地址：`/preview.html?url=<文件地址>`。
/// 与 /preview/{task_id}（签名模式）不同，这里不做签名校验——页面自行走
/// 「建任务 → 轮询 → 渲染」，建任务时的签名由调用方按 auth 配置带上。
/// 路径与 dev 下 vite 直接服务的 /preview.html 保持一致，示例代码无需区分环境。
pub async fn preview_page_html() -> Response {
    // 页面为运行时资源：allinone 镜像内置于 /app/gateway/static，本地开发需先构建
    // 前端（cd view && ./build.sh），现场也可用 PREVIEW_TEMPLATE_PATH 指向自备页面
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
    Html(template).into_response()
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
    body: Result<Json<CreateTaskRequest>, axum::extract::rejection::JsonRejection>,
) -> Response {
    let service = make_service(&state);

    // upload 场景并发限流暂不启用（本接口是建任务而非文件上传，按 IP 限并发 1 误伤正常调用）；
    // 需要时接回 rate_limiter.try_acquire("upload", ip) / release 成对调用即可。

    let result = match body {
        Err(rej) => Err((
            ErrorCodeConstants::BAD_REQUEST.code,
            format!("请求体不合法: {rej}"),
        )),
        // CreateTaskData 直接序列化（命中复用时附带可选 preview_url）
        Ok(Json(req)) => {
            service
                .create_task(CreateTaskRequest {
                    file_url: req.file_url,
                    file_name: req.file_name,
                    force: req.force,
                })
                .await
        }
    };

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

/// GET /preview/{task_id}?expires=&sign= —— 验签后原样返回 view 构建的预览页（Vue SPA）。
/// 不做任何服务端注入：预览页自己从 URL 解析 task_id / expires / sign 并拼流式地址
/// `/api/doc/files/{task_id}?expires=&sign=`（同一签名串，见 view/src/preview.ts）；
/// 真正的数据防护在流式接口的验签上。
pub async fn preview_page(
    State(state): State<AppState>,
    axum::extract::Path(task_id): axum::extract::Path<String>,
    Query(params): Query<HashMap<String, String>>,
) -> Response {
    let (Some(expires), Some(sign_str)) = (params.get("expires"), params.get("sign")) else {
        // 浏览器直接访问预览页的场景 → 跳错误页（预览地址缺少签名参数）
        return error_page_redirect(
            403,
            "%E9%A2%84%E8%A7%88%E5%9C%B0%E5%9D%80%E7%BC%BA%E5%B0%91%E7%AD%BE%E5%90%8D%E5%8F%82%E6%95%B0",
        );
    };

    if let Err(e) = verify_sign(&state, &task_id, expires, sign_str) {
        return sign_error_page_redirect(e);
    }

    // 页面为运行时资源：allinone 镜像内置于 /app/gateway/static，本地开发需先构建
    // 前端（cd view && ./build.sh），现场也可用 PREVIEW_TEMPLATE_PATH 指向自备页面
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
    Html(template).into_response()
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

    // 按任务解析产物路径：url_sha256 命名优先，缺失回退 {task_id}.pdf（历史任务）。
    // 文件名由 gateway 侧列推导（url_sha256/task_id），不采信外部输入拼接路径
    let service = make_service(&state);
    let (model, artifact) = match service.task_with_artifact(&task_id).await {
        Ok(Some(pair)) => pair,
        Ok(None) => {
            return error_response(
                StatusCode::NOT_FOUND,
                doc_err::DOC_NOT_FOUND.code,
                doc_err::DOC_NOT_FOUND.msg,
            );
        }
        Err(e) => {
            log::error!("task_id={task_id} 产物路径解析失败: {e}");
            return error_response(
                StatusCode::INTERNAL_SERVER_ERROR,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.code,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.msg,
            );
        }
    };

    // 产物缺失时：PDF 直通任务按 pdf_passthrough 模式回源（proxy 反代 / redirect 302）；
    // 其余情况（转码型任务无产物 / 直通任务非 success）一律 404
    let artifact = match artifact {
        Some(p) => p,
        None => {
            if crate::service::doc_task_service::is_pdf_passthrough(&model) {
                return match state.doc_config.pdf_passthrough.as_str() {
                    "redirect" => {
                        log::info!("task_id={task_id} PDF 直通 302 跳源");
                        axum::response::Redirect::temporary(&model.source_url).into_response()
                    }
                    // proxy（默认）与未知值一律反代：源站无需 CORS，源地址不暴露
                    _ => proxy_source(&model.source_url, &headers).await,
                };
            }
            return error_response(
                StatusCode::NOT_FOUND,
                doc_err::DOC_NOT_FOUND.code,
                doc_err::DOC_NOT_FOUND.msg,
            );
        }
    };
    let bytes = match tokio::fs::read(&artifact).await {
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
    // Content-Type 按盘上实际产物扩展名决定：xls/xlsx 产物为 HTML，
    // 历史 xlsx 行回退的 {task_id}.pdf 仍按 PDF 下发（优雅降级）
    let content_type = content_type_for_artifact(&artifact);

    // Range 支持：单一区间 bytes=a-b（b 可省略），简化实现不处理多区间/后缀区间
    if let Some(range) = headers.get(header::RANGE).and_then(|v| v.to_str().ok()) {
        if let Some((start, end)) = parse_range(range, total) {
            let slice = &bytes[start as usize..=(end as usize)];
            let content_range = format!("bytes {start}-{end}/{total}");
            return (
                StatusCode::PARTIAL_CONTENT,
                [
                    (header::CONTENT_TYPE, content_type),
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
            (header::CONTENT_TYPE, content_type),
            (header::ACCEPT_RANGES, "bytes"),
            (header::CONTENT_LENGTH, &total.to_string()),
        ],
        Body::from(bytes),
    )
        .into_response()
}

// ========== HTML 产物图片外链（xls/xlsx 静态资源） ==========

/// GET /api/doc/asset/{key}/{filename} —— HTML 产物的图片静态下发。
///
/// key 为产物键（url_sha256 64 位 hex 或旧命名 task_id 32 位 hex），本身是不可猜测的
/// 能力令牌，且内容为转码衍生物（非源文件），故不走资源级验签；文件名与扩展名走
/// 白名单，杜绝路径穿越。worker 转码时已把 src 重写为该路由的绝对路径。
pub async fn get_asset(
    State(state): State<AppState>,
    axum::extract::Path((key, filename)): axum::extract::Path<(String, String)>,
) -> Response {
    let Some(relative) = sanitize_asset_path(&key, &filename) else {
        return error_response(StatusCode::NOT_FOUND, doc_err::DOC_NOT_FOUND.code, doc_err::DOC_NOT_FOUND.msg);
    };
    let path = std::path::Path::new(&state.doc_config.output_dir).join(relative);
    let bytes = match tokio::fs::read(&path).await {
        Ok(b) => b,
        Err(_) => {
            return error_response(StatusCode::NOT_FOUND, doc_err::DOC_NOT_FOUND.code, doc_err::DOC_NOT_FOUND.msg);
        }
    };
    let content_type = image_content_type(&filename);
    (
        StatusCode::OK,
        [
            (header::CONTENT_TYPE, content_type),
            // 同 key 同名内容不变（同源文件重复转码产物一致），可长缓存
            (
                header::HeaderName::from_static("cache-control"),
                "public, max-age=86400",
            ),
        ],
        Body::from(bytes),
    )
        .into_response()
}

/// 校验资产路径并返回相对路径：key 必须是 32/64 位小写 hex，filename 必须是带白名单
/// 扩展名的纯文件名（无目录成分）；非法返回 None
fn sanitize_asset_path(key: &str, filename: &str) -> Option<std::path::PathBuf> {
    let is_hex = |s: &str| {
        (s.len() == 32 || s.len() == 64)
            && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
    };
    if !is_hex(key) {
        return None;
    }
    // 纯文件名：不允许目录分隔符、".."、空名
    if filename.is_empty()
        || filename.contains('/')
        || filename.contains('\\')
        || filename.ends_with('.')
    {
        return None;
    }
    if image_content_type(filename).is_empty() {
        return None;
    }
    Some(std::path::PathBuf::from(format!("assets/{key}/{filename}")))
}

/// 图片扩展名 → Content-Type；不在白名单返回空串
fn image_content_type(filename: &str) -> &'static str {
    let lower = filename.to_ascii_lowercase();
    if lower.ends_with(".png") {
        "image/png"
    } else if lower.ends_with(".jpg") || lower.ends_with(".jpeg") {
        "image/jpeg"
    } else if lower.ends_with(".gif") {
        "image/gif"
    } else if lower.ends_with(".svg") {
        "image/svg+xml"
    } else if lower.ends_with(".bmp") {
        "image/bmp"
    } else if lower.ends_with(".webp") {
        "image/webp"
    } else {
        ""
    }
}

// ========== PDF 直通反代 ==========

/// PDF 直通反代：流式回源拉取源 URL 并转发给浏览器（边拉边吐，不落盘）。
/// 转发 Range 头（pdf.js 翻页按需拉字节段），透传与下发相关的响应头；
/// 源 URL 建任务时已过 SSRF 校验，此处不重复校验。
async fn proxy_source(source_url: &str, headers: &HeaderMap) -> Response {
    static CLIENT: std::sync::OnceLock<reqwest::Client> = std::sync::OnceLock::new();
    let client = CLIENT.get_or_init(|| {
        reqwest::Client::builder()
            // 只设连接超时，不设总超时：1GB 级源文件整体下拖时间不可预估，
            // 总超时会在大文件传输中途掐断连接
            .connect_timeout(std::time::Duration::from_secs(10))
            .redirect(reqwest::redirect::Policy::limited(5))
            .build()
            .expect("reqwest client 构建失败")
    });

    let mut req = client.get(source_url);
    if let Some(range) = headers.get(header::RANGE).and_then(|v| v.to_str().ok()) {
        req = req.header(header::RANGE.as_str(), range);
    }

    let upstream = match req.send().await {
        Ok(r) => r,
        Err(e) => {
            log::error!("PDF 直通反代回源失败 url={source_url} err={e}");
            return error_response(
                StatusCode::BAD_GATEWAY,
                doc_err::DOC_TRANSCODE_FAILED.code,
                "源文件拉取失败，请稍后重试",
            );
        }
    };

    let status = StatusCode::from_u16(upstream.status().as_u16())
        .unwrap_or(StatusCode::BAD_GATEWAY);
    let mut resp = Response::builder().status(status);
    // 透传 Range 语义相关头 + 缓存校验头（pdf.js 依赖 Content-Length/Content-Range）
    for name in [
        header::CONTENT_TYPE,
        header::CONTENT_LENGTH,
        header::ACCEPT_RANGES,
        header::HeaderName::from_static("content-range"),
        header::ETAG,
        header::LAST_MODIFIED,
    ] {
        if let Some(v) = upstream.headers().get(&name) {
            resp = resp.header(&name, v);
        }
    }

    match resp.body(Body::from_stream(upstream.bytes_stream())) {
        Ok(body) => body.into_response(),
        Err(e) => {
            log::error!("PDF 直通反代响应体构建失败 err={e}");
            error_response(
                StatusCode::INTERNAL_SERVER_ERROR,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.code,
                ErrorCodeConstants::INTERNAL_SERVER_ERROR.msg,
            )
        }
    }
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

// ========== 浏览器错误页 ==========

/// 错误页跳转：/static/error.html（view/public/error.html 构建产物），
/// 页面从查询参数 `?code=&msg=`（URL 编码）读取展示文案。
pub fn error_page_redirect(code: u16, msg_encoded: &str) -> Response {
    axum::response::Redirect::temporary(&format!(
        "/static/error.html?code={code}&msg={msg_encoded}"
    ))
    .into_response()
}

/// /preview 验签失败 → 跳浏览器错误页（消息为预编码的 URL 转义串）
fn sign_error_page_redirect(e: VerifyError) -> Response {
    match e {
        // 预览地址已过期
        VerifyError::Expired => {
            error_page_redirect(403, "%E9%A2%84%E8%A7%88%E5%9C%B0%E5%9D%80%E5%B7%B2%E8%BF%87%E6%9C%9F")
        }
        // 预览地址签名不合法
        VerifyError::BadSignature => {
            error_page_redirect(403, "%E9%A2%84%E8%A7%88%E5%9C%B0%E5%9D%80%E7%AD%BE%E5%90%8D%E4%B8%8D%E5%90%88%E6%B3%95")
        }
    }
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

/// 产物 Content-Type 按盘上实际产物扩展名：html → text/html（LO Calc 导出
/// 固定 UTF-8 meta）、ofd → application/ofd（前端 cnofd 渲染），
/// 其余（含历史回退 .pdf）→ application/pdf
fn content_type_for_artifact(path: &std::path::Path) -> &'static str {
    match path.extension().and_then(|e| e.to_str()) {
        Some(ext) if ext.eq_ignore_ascii_case("html") => "text/html; charset=utf-8",
        Some(ext) if ext.eq_ignore_ascii_case("ofd") => "application/ofd",
        _ => "application/pdf",
    }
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
    fn test_preview_template_path_default() {
        // 未设置 PREVIEW_TEMPLATE_PATH 时取 cwd 下的 static/preview.html
        let path = preview_template_path();
        assert!(!path.as_os_str().is_empty());
    }

    #[test]
    fn test_sanitize_asset_path() {
        let sha = "84a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6";
        let task_id = "0123456789abcdef0123456789abcdef";
        // 合法：sha / task_id 键 + 白名单图片名
        assert_eq!(
            sanitize_asset_path(sha, "img1.png"),
            Some(std::path::PathBuf::from(format!("assets/{sha}/img1.png")))
        );
        assert_eq!(
            sanitize_asset_path(task_id, "x_html_1.jpg").is_some(),
            true
        );
        // 非法 key：长度不对、非 hex、路径穿越
        assert_eq!(sanitize_asset_path(&sha[..63], "img1.png"), None);
        assert_eq!(sanitize_asset_path(&sha.to_uppercase(), "img1.png"), None);
        assert_eq!(sanitize_asset_path("../x", "img1.png"), None);
        assert_eq!(sanitize_asset_path("", "img1.png"), None);
        // 非法 filename：目录成分、空名、非白名单扩展名、无扩展名
        assert_eq!(sanitize_asset_path(sha, "../escape.png"), None);
        assert_eq!(sanitize_asset_path(sha, "a/b.png"), None);
        assert_eq!(sanitize_asset_path(sha, "a\\b.png"), None);
        assert_eq!(sanitize_asset_path(sha, ""), None);
        assert_eq!(sanitize_asset_path(sha, "img1.html"), None);
        assert_eq!(sanitize_asset_path(sha, "noext"), None);
    }
}
