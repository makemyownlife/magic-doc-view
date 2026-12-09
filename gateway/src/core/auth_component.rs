//! 调用方签名认证（与兄弟项目 douyin-assistant 的 auth_component 同款三头模式）
//!
//! - 请求头：`clientId` + `timestamp`（毫秒）+ `signature`
//! - 签名算法：`Base64(HMAC-SHA256(clientId + timestamp, clientSecret))`
//! - 防护定位：证明调用方持有约定 secret，挡第三方/爬虫滥用。
//!   secret 打包在前端产物里，属"防君子不防小人"，非真正身份安全。
//!   时间戳目前仅参与签名不校验新鲜度（与 douyin 一致），如需防重放可加过期窗口。
//!
//! 应用范围：`POST /api/doc/tasks`、`GET /api/doc/tasks/{id}`（建任务/查任务）。
//! `/preview/{id}` 与 `/api/doc/files/{id}` 走各自的资源级验签（expires+sign），
//! 不叠加本中间件。

use axum::{
    extract::{Request, State},
    http::{HeaderMap, StatusCode},
    middleware::Next,
    response::{IntoResponse, Json, Response},
};
use base64::{engine::general_purpose::STANDARD, Engine};
use hmac::{Hmac, Mac};
use sha2::Sha256;

use crate::core::config_component::AuthConfig;
use crate::domain::result_enum::{CommonResult, ErrorCodeConstants};

type HmacSha256 = Hmac<Sha256>;

const HEADER_CLIENT_ID: &str = "clientId";
const HEADER_TIMESTAMP: &str = "timestamp";
const HEADER_SIGNATURE: &str = "signature";

/// 计算签名（HMAC-SHA256 → Base64），与 douyin-assistant 前端 simple-sign.ts 一致
pub fn calculate_signature(client_id: &str, timestamp: &str, secret: &str) -> String {
    let mut mac = HmacSha256::new_from_slice(secret.as_bytes()).expect("HMAC 接受任意长度密钥");
    mac.update(format!("{client_id}{timestamp}").as_bytes());
    STANDARD.encode(mac.finalize().into_bytes())
}

fn header_str<'a>(headers: &'a HeaderMap, name: &str) -> Option<&'a str> {
    headers.get(name)?.to_str().ok()
}

fn unauthorized(msg: &str) -> Response {
    let mut resp = Json(CommonResult::<()>::error(
        ErrorCodeConstants::UNAUTHORIZED.code,
        msg,
    ))
    .into_response();
    *resp.status_mut() = StatusCode::UNAUTHORIZED;
    resp
}

/// 签名认证中间件（仅挂载在需要鉴权的路由上）
pub async fn sign_auth_middleware(
    State(auth): State<AuthConfig>,
    request: Request,
    next: Next,
) -> Response {
    let headers = request.headers().clone();

    let Some(client_id) = header_str(&headers, HEADER_CLIENT_ID) else {
        return unauthorized("缺少 clientId 请求头");
    };
    let Some(timestamp) = header_str(&headers, HEADER_TIMESTAMP) else {
        return unauthorized("缺少 timestamp 请求头");
    };
    let Some(signature) = header_str(&headers, HEADER_SIGNATURE) else {
        return unauthorized("缺少 signature 请求头");
    };

    if client_id != auth.client_id {
        return unauthorized("clientId 未注册");
    }

    // 与 douyin 一致使用 == 比较；如需抗时序侧信道可换常量时间比对
    if calculate_signature(client_id, timestamp, &auth.client_secret) != signature {
        return unauthorized("签名不合法");
    }

    next.run(request).await
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_calculate_signature_matches_known_vector() {
        // 期望值由 python3 独立计算：HMAC-SHA256(key=b'test-secret',
        // msg=b'test-client1700000000000') 的 Base64
        assert_eq!(
            calculate_signature("test-client", "1700000000000", "test-secret"),
            "G3jpuSiWnosv14WAKhle6BKh+a6B5aTgbcA4pHq9llU="
        );
    }

    #[test]
    fn test_calculate_signature_changes_with_inputs() {
        let base = calculate_signature("c1", "1000", "secret");
        assert_ne!(base, calculate_signature("c2", "1000", "secret"));
        assert_ne!(base, calculate_signature("c1", "2000", "secret"));
        assert_ne!(base, calculate_signature("c1", "1000", "other-secret"));
    }
}
