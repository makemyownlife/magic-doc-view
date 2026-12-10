use axum::response::{IntoResponse, Json, Response};
use serde::{Deserialize, Serialize};

/// 通用返回结果
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CommonResult<T> {
    /// 错误码
    pub code: i32,
    /// 返回数据
    #[serde(skip_serializing_if = "Option::is_none")]
    pub data: Option<T>,
    /// 错误提示，用户可阅读
    pub msg: String,
}

// 为 CommonResult 实现 IntoResponse，使其可以直接作为 axum handler 的返回类型
impl<T: Serialize> IntoResponse for CommonResult<T> {
    fn into_response(self) -> Response {
        Json(self).into_response()
    }
}

impl<T> CommonResult<T> {
    /// 创建错误响应
    pub fn error(code: i32, msg: &str) -> Self {
        CommonResult {
            code,
            data: None,
            msg: msg.to_string(),
        }
    }

    /// 创建错误响应（使用错误码常量）
    pub fn error_with_code(error_code: &ErrorCode) -> Self {
        CommonResult {
            code: error_code.code,
            data: None,
            msg: error_code.msg.to_string(),
        }
    }

    /// 创建成功响应
    pub fn success(data: T) -> Self {
        CommonResult {
            code: ErrorCodeConstants::SUCCESS.code,
            data: Some(data),
            msg: String::new(),
        }
    }

    /// 创建成功响应（无数据）
    pub fn success_empty() -> Self {
        CommonResult {
            code: ErrorCodeConstants::SUCCESS.code,
            data: None,
            msg: String::new(),
        }
    }

    /// 判断是否成功
    pub fn is_success(&self) -> bool {
        self.code == ErrorCodeConstants::SUCCESS.code
    }

    /// 判断是否失败
    pub fn is_error(&self) -> bool {
        !self.is_success()
    }

    /// 拆包成标准 Result：成功时 Ok(data)；失败时 Err((错误码, 消息))，
    /// 调用方用 `CommonResult::error(code, &msg)` 重建响应（避免携带无关的
    /// 泛型数据类型跨函数传递）。仅用于「成功必有数据」的接口；
    /// `success_empty()` 构造的无数据结果请用 `is_error()` 判断。
    pub fn into_result(self) -> Result<T, (i32, String)> {
        if self.is_success() {
            return match self.data {
                Some(data) => Ok(data),
                None => Err((ErrorCodeConstants::UNKNOWN.code, "成功响应缺少数据".to_string())),
            };
        }
        Err((self.code, self.msg))
    }
}

/// 错误码
#[derive(Debug, Clone, Copy)]
pub struct ErrorCode {
    pub code: i32,
    pub msg: &'static str,
}

impl ErrorCode {
    pub const fn new(code: i32, msg: &'static str) -> Self {
        ErrorCode { code, msg }
    }
}

/// 全局错误码常量
pub mod ErrorCodeConstants {
    use super::ErrorCode;

    /// 成功
    pub const SUCCESS: ErrorCode = ErrorCode::new(0, "成功");

    // ========== 客户端错误段 ==========

    /// 请求参数不正确
    pub const BAD_REQUEST: ErrorCode = ErrorCode::new(400, "请求参数不正确");
    /// 账号未登录
    pub const UNAUTHORIZED: ErrorCode = ErrorCode::new(401, "账号未登录");
    /// 没有该操作权限
    pub const FORBIDDEN: ErrorCode = ErrorCode::new(403, "没有该操作权限");
    /// 请求未找到
    pub const NOT_FOUND: ErrorCode = ErrorCode::new(404, "请求未找到");
    /// 请求方法不正确
    pub const METHOD_NOT_ALLOWED: ErrorCode = ErrorCode::new(405, "请求方法不正确");
    /// 请求体过大
    pub const PAYLOAD_TOO_LARGE: ErrorCode = ErrorCode::new(413, "请求体过大");
    /// 请求失败，请稍后重试
    pub const LOCKED: ErrorCode = ErrorCode::new(423, "请求失败，请稍后重试");
    /// 请求过于频繁，请稍后重试（随 upload 并发限流一起暂未启用）
    #[allow(dead_code)]
    pub const TOO_MANY_REQUESTS: ErrorCode = ErrorCode::new(429, "请求过于频繁，请稍后重试");

    // ========== 服务端错误段 ==========

    /// 系统异常
    pub const INTERNAL_SERVER_ERROR: ErrorCode = ErrorCode::new(500, "系统异常");
    /// 功能未实现/未开启
    pub const NOT_IMPLEMENTED: ErrorCode = ErrorCode::new(501, "功能未实现/未开启");
    /// 错误的配置项
    pub const ERROR_CONFIGURATION: ErrorCode = ErrorCode::new(502, "错误的配置项");

    // ========== 自定义错误段 ==========

    /// 重复请求，请稍后重试
    pub const REPEATED_REQUESTS: ErrorCode = ErrorCode::new(900, "重复请求，请稍后重试");

    /// 未知错误
    pub const UNKNOWN: ErrorCode = ErrorCode::new(999, "未知错误");
}

/// 文档预览相关错误码常量
pub mod doc_view_error_code_constants {
    use super::ErrorCode;

    /// 文档不存在
    pub const DOC_NOT_FOUND: ErrorCode = ErrorCode::new(1_000_700_001, "文档不存在");
    /// 文档格式不支持
    pub const DOC_FORMAT_UNSUPPORTED: ErrorCode = ErrorCode::new(1_000_700_002, "文档格式不支持");
    /// 文档转码失败
    pub const DOC_TRANSCODE_FAILED: ErrorCode = ErrorCode::new(1_000_700_003, "文档转码失败，请稍后重试");
    /// 文档转码中，请稍后重试
    pub const DOC_TRANSCODING: ErrorCode = ErrorCode::new(1_000_700_004, "文档转码中，请稍后重试");
    /// 预览地址已过期
    pub const PREVIEW_URL_EXPIRED: ErrorCode = ErrorCode::new(1_000_700_005, "预览地址已过期");
}
