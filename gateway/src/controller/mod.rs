use axum::{
    extract::{Request, State},
    http::StatusCode,
    middleware::Next,
    response::{IntoResponse, Json, Response},
    routing::{get, post},
    Router,
};
use tower_http::cors::{Any, CorsLayer};
use tower_http::services::ServeDir;

use crate::core::db_component::AppState;
use crate::domain::result_enum::{CommonResult, ErrorCodeConstants};

pub mod doc_controller;

// ========== 日志中间件 ==========

const SLOW_REQUEST_THRESHOLD_MS: u64 = 150;

/// 请求日志中间件（记录所有请求的 URL，超过阈值打印耗时）
async fn log_middleware(request: Request, next: Next) -> Response {
    let method = request.method().clone();
    let uri = request.uri().clone();

    let start = std::time::Instant::now();

    let response = next.run(request).await;

    let elapsed = start.elapsed();
    let elapsed_ms = elapsed.as_millis() as u64;
    if elapsed_ms > SLOW_REQUEST_THRESHOLD_MS {
        log::info!(
            "API 请求 - 方法: {}, URL: {}, 耗时: {}ms",
            method,
            uri,
            elapsed_ms
        );
    }

    response
}

// ========== 公开接口 ==========

// /health -> 健康检查接口
async fn health_check() -> CommonResult<String> {
    CommonResult::success("ok".to_string())
}

// /api/test -> 在 Redis 中设置一个值并返回（示例接口，验证 Redis 连通性）
async fn helloworld(State(state): State<AppState>) -> CommonResult<String> {
    let key = "test_key";
    let value = "helloworld_value";
    match state.redis.set(key, value).await {
        Ok(_) => CommonResult::success(format!("已设置 Redis: {} = {}", key, value)),
        Err(_) => CommonResult::error_with_code(&ErrorCodeConstants::INTERNAL_SERVER_ERROR),
    }
}

// 404 响应（用于未匹配的路由）：
// /api/* 保持 JSON（接口调用方）；其余路径原地渲染错误页（地址栏不变，
// 无 ?msg= 时页面展示默认文案"很抱歉，您当前访问的页面不存在..."）
async fn not_found(uri: axum::http::Uri) -> Response {
    if uri.path().starts_with("/api/") {
        return (
            StatusCode::NOT_FOUND,
            Json(CommonResult::<()>::error(404, "接口不存在")),
        )
            .into_response();
    }
    match tokio::fs::read_to_string("static/error.html").await {
        Ok(html) => (StatusCode::NOT_FOUND, axum::response::Html(html)).into_response(),
        Err(e) => {
            log::error!("读取错误页失败 static/error.html err={e}");
            (
                StatusCode::NOT_FOUND,
                Json(CommonResult::<()>::error(404, "页面不存在")),
            )
                .into_response()
        }
    }
}

/// 暴露一个 router，供 main 里挂载
pub fn create_router(app_state: AppState) -> Router {
    // 配置 CORS 跨域中间件
    let cors = CorsLayer::new()
        .allow_origin(Any) // 允许所有来源（生产环境建议指定具体域名）
        .allow_methods(Any) // 允许所有 HTTP 方法
        .allow_headers(Any); // 允许所有请求头

    // ========== 创建路由 ==========
    // 受签名保护的文档任务接口（auth 未配置时不启用，保持开放，既有调用方不受影响）
    let doc_protected = Router::new()
        .route("/api/doc/tasks", post(doc_controller::create_task))
        .route("/api/doc/tasks/{task_id}", get(doc_controller::query_task));
    let doc_protected = match app_state.auth.clone() {
        Some(auth) => doc_protected.route_layer(axum::middleware::from_fn_with_state(
            (*auth).clone(),
            crate::core::auth_component::sign_auth_middleware,
        )),
        None => doc_protected,
    };

    let app = Router::new()
        // 首页（?url= 一站式预览入口，返回 static/index.html）
        .route("/", get(doc_controller::home_page))
        // 预览页一站式入口（?url= 自建任务，不验签；路径与 dev vite 的 /preview.html 一致）
        .route("/preview.html", get(doc_controller::preview_page_html))
        // 健康检查接口
        .route("/health", get(health_check))
        // 示例接口
        .route("/api/test", get(helloworld))
        // 预览页与流式下发：有各自的资源级验签（expires+sign），不叠加调用方签名
        .route("/preview/{task_id}", get(doc_controller::preview_page))
        .route("/api/doc/files/{task_id}", get(doc_controller::download_file))
        // HTML 产物图片外链（xls/xlsx 静态资源）：key 为 32/64 位 hex（task_id/url_sha256），
        // 本身不可猜测、内容为转码衍生物，故不走验签
        .route("/api/doc/asset/{key}/{filename}", get(doc_controller::get_asset))
        // 文档任务接口（签名认证）
        .merge(doc_protected)
        // 静态文件：/static/<文件> → 进程 cwd 下的 static/<文件>（view 前端构建产物，
        // 由 view/build.sh 拷入或 allinone 镜像 view-builder 阶段烤入）。
        // 相对路径依赖 cwd = gateway/（restart.sh 是 cd gateway && cargo run）；
        // 换 cwd 启动会 404，届时改成配置项或绝对路径。
        .nest_service("/static", ServeDir::new("static"))
        // 404 处理（处理所有未匹配的路由）
        .fallback(not_found)
        .with_state(app_state)
        .layer(cors)
        .layer(axum::middleware::from_fn(log_middleware));

    app
}
