//! 预览地址 HMAC-SHA256 签名
//!
//! 对外签发的预览地址必须带签名 + 过期时间（kkFileView 的无鉴权 URL 不学，
//! 见 docs/00 分析）。签名串为 `{task_id}.{expires_unix_secs}`，同一签名允许多次
//! 使用——pdf.js 分片请求带不了自定义 header，令牌不能一次性。

use hmac::{Hmac, Mac};
use sha2::Sha256;

type HmacSha256 = Hmac<Sha256>;

/// 验签失败原因
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum VerifyError {
    /// 已过期
    Expired,
    /// 签名不匹配（伪造/篡改）
    BadSignature,
}

/// 计算签名（小写 hex）
pub fn sign(secret: &str, task_id: &str, expires: u64) -> String {
    let mut mac = HmacSha256::new_from_slice(secret.as_bytes()).expect("HMAC 接受任意长度密钥");
    mac.update(format!("{task_id}.{expires}").as_bytes());
    hex::encode(mac.finalize().into_bytes())
}

/// 验签：先查过期再比对签名（常量时间比对，防时序攻击）
pub fn verify(secret: &str, task_id: &str, expires: u64, sign_str: &str) -> Result<(), VerifyError> {
    if expires < now_unix_secs() {
        return Err(VerifyError::Expired);
    }

    let expected = sign(secret, task_id, expires);
    let ok = hex_decode_ok(&expected, sign_str);
    if ok {
        Ok(())
    } else {
        Err(VerifyError::BadSignature)
    }
}

/// 签发预览地址（相对路径）：`/preview/{task_id}?expires=..&sign=..`
pub fn issue_preview_url(secret: &str, task_id: &str, ttl_secs: u64) -> String {
    let expires = now_unix_secs() + ttl_secs;
    let sign_str = sign(secret, task_id, expires);
    format!("/preview/{task_id}?expires={expires}&sign={sign_str}")
}

fn now_unix_secs() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// 常量时间比对两个 hex 串（长度不同直接判否）
fn hex_decode_ok(expected_hex: &str, actual: &str) -> bool {
    if expected_hex.len() != actual.len() {
        return false;
    }
    // hmac crate 提供 verify_slice，但需要字节形式；hex 场景手动做常量时间异或
    let mut diff = 0u8;
    for (a, b) in expected_hex.bytes().zip(actual.bytes()) {
        diff |= a ^ b;
    }
    diff == 0
}

/// hex 编码（避免单独引入 hex crate）
mod hex {
    pub fn encode(bytes: impl AsRef<[u8]>) -> String {
        bytes
            .as_ref()
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SECRET: &str = "test-secret";

    #[test]
    fn test_sign_deterministic_hex() {
        let s1 = sign(SECRET, "t-1", 1000);
        let s2 = sign(SECRET, "t-1", 1000);
        assert_eq!(s1, s2);
        assert_eq!(s1.len(), 64); // SHA-256 hex
        assert!(s1.chars().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase()));
    }

    #[test]
    fn test_verify_ok_and_expired() {
        let expires = now_unix_secs() + 600;
        let s = sign(SECRET, "t-1", expires);
        assert_eq!(verify(SECRET, "t-1", expires, &s), Ok(()));

        // 过期拒绝（以当前时间为基准倒推）
        assert_eq!(verify(SECRET, "t-1", now_unix_secs() - 10, &s), Err(VerifyError::Expired));
    }

    #[test]
    fn test_verify_bad_signature() {
        let expires = now_unix_secs() + 600;
        assert_eq!(
            verify(SECRET, "t-1", expires, "deadbeef"),
            Err(VerifyError::BadSignature)
        );
        // 换密钥 / 换 task_id 均不匹配
        let s = sign("other-secret", "t-1", expires);
        assert_eq!(verify(SECRET, "t-1", expires, &s), Err(VerifyError::BadSignature));
        let s = sign(SECRET, "t-2", expires);
        assert_eq!(verify(SECRET, "t-1", expires, &s), Err(VerifyError::BadSignature));
    }

    #[test]
    fn test_issue_preview_url_shape() {
        let url = issue_preview_url(SECRET, "abc-123", 3600);
        let (path, query) = url.split_once('?').unwrap();
        assert_eq!(path, "/preview/abc-123");

        let mut expires = None;
        let mut sign_str = None;
        for kv in query.split('&') {
            if let Some((k, v)) = kv.split_once('=') {
                match k {
                    "expires" => expires = Some(v.to_string()),
                    "sign" => sign_str = Some(v.to_string()),
                    _ => {}
                }
            }
        }
        let expires: u64 = expires.unwrap().parse().unwrap();
        let sign_str = sign_str.unwrap();
        // URL 内的签名可用 verify 复原验证
        assert_eq!(verify(SECRET, "abc-123", expires, &sign_str), Ok(()));
    }
}
