//! 源文件 URL 校验：解析 → scheme → SSRF → 扩展名白名单
//!
//! SSRF 防护是本服务的核心安全边界（kkFileView 历史上有过相关 CVE）：
//! gateway 是 URL 入口，必须在入队前拦截内网地址；worker 盲拉，不做二次校验。
//! 校验分两层：`validate`（纯同步，文本/IP 黑名单）+ `validate_with_dns`
//! （异步，DNS 解析后所有 IP 过同一黑名单，防 rebinding）。

use std::net::IpAddr;
use url::Url;

/// 校验通过后返回的解析结果
#[derive(Debug, Clone)]
pub struct CheckedUrl {
    pub url: Url,
    /// 扩展名（小写，无点），来自 URL path 最后一段
    pub file_ext: String,
    /// 文件名（URL path 最后一段；无法提取时回退 `{随机}.{ext}` 由调用方处理）
    pub file_name: String,
}

/// 校验失败原因（用于映射错误码与日志）
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UrlError {
    /// 解析失败 / scheme 不对 / 内网地址（SSRF）
    Invalid(&'static str),
    /// 扩展名不在白名单
    UnsupportedFormat(String),
}

impl UrlError {
    /// 中文错误描述
    pub fn message(&self) -> String {
        match self {
            UrlError::Invalid(reason) => format!("文件地址不合法：{reason}"),
            UrlError::UnsupportedFormat(ext) => format!("文档格式不支持：{ext}"),
        }
    }
}

/// 同步校验：解析 + scheme + 文本级 SSRF + 扩展名白名单
///
/// `allow_exts` 为小写无点扩展名（来自 doc.allow_exts 配置）。
pub fn validate(raw: &str, allow_exts: &[String]) -> Result<CheckedUrl, UrlError> {
    let url = Url::parse(raw).map_err(|_| UrlError::Invalid("URL 无法解析"))?;

    if !matches!(url.scheme(), "http" | "https") {
        return Err(UrlError::Invalid("仅支持 http/https 协议"));
    }

    let host = url
        .host_str()
        .ok_or(UrlError::Invalid("URL 缺少主机名"))?;

    // 文本级 SSRF：localhost / 无 dot 裸主机名（可被 /etc/hosts 或内网 DNS 指到内网）
    let lower_host = host.to_lowercase();
    if lower_host == "localhost" || !lower_host.contains('.') {
        return Err(UrlError::Invalid("不允许访问内网主机"));
    }

    // host 是 IP 字面量时直接过黑名单；域名交由 validate_with_dns 解析后校验
    if let Ok(ip) = lower_host.parse::<IpAddr>() {
        if is_forbidden_ip(&ip) {
            return Err(UrlError::Invalid("不允许访问内网地址"));
        }
    }

    // 扩展名：URL path 最后一段的后缀（剥离 query 由 Url::parse 完成）
    let last_segment = url
        .path_segments()
        .and_then(|segs| segs.last())
        .unwrap_or("")
        .to_string();
    let ext = last_segment
        .rsplit('.')
        .next()
        .unwrap_or("")
        .to_lowercase();

    // 无扩展名或不在白名单都拒绝（转码面最小化，见 docs/00 分析）
    if ext.is_empty() || last_segment == ext {
        return Err(UrlError::Invalid("URL 无法识别文件扩展名"));
    }
    if !allow_exts.iter().any(|a| a == &ext) {
        return Err(UrlError::UnsupportedFormat(ext));
    }

    Ok(CheckedUrl {
        url,
        file_ext: ext,
        file_name: last_segment,
    })
}

/// 异步校验：在 `validate` 基础上做 DNS 解析校验，解析出的所有 IP 过黑名单
///
/// DNS 解析失败视为不可信，直接拒绝（防 rebinding：域名首查指向公网、
/// 下载时二次解析指向内网）。
pub async fn validate_with_dns(raw: &str, allow_exts: &[String]) -> Result<CheckedUrl, UrlError> {
    let checked = validate(raw, allow_exts)?;

    let host = checked.url.host_str().unwrap_or("");
    // IP 字面量无需再解析
    if host.parse::<IpAddr>().is_ok() {
        return Ok(checked);
    }

    let host_owned = host.to_string();
    let addrs = tokio::net::lookup_host((host_owned.as_str(), 80u16))
        .await
        .map_err(|_| UrlError::Invalid("主机名解析失败"))?;

    for addr in addrs {
        let ip = addr.ip();
        if is_forbidden_ip(&ip) {
            return Err(UrlError::Invalid("不允许访问内网地址"));
        }
    }

    Ok(checked)
}

/// 内网 / 保留地址黑名单
///
/// 覆盖：回环、RFC1918 私网、链路本地（含 169.254.169.254 云元数据端点）、
/// 未指定地址、运营商级 NAT（100.64/10）、IPv6 回环/ULA/链路本地。
pub fn is_forbidden_ip(ip: &IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => {
            let o = v4.octets();
            o[0] == 127                       // 127.0.0.0/8 回环
                || o[0] == 10                 // 10.0.0.0/8
                || (o[0] == 172 && (o[1] & 0xf0) == 16)  // 172.16.0.0/12
                || (o[0] == 192 && o[1] == 168)          // 192.168.0.0/16
                || (o[0] == 169 && o[1] == 254)          // 169.254.0.0/16 链路本地/云元数据
                || o[0] == 0                       // 0.0.0.0/8
                || (o[0] == 100 && (o[1] & 0xc0) == 64)  // 100.64.0.0/10 CGNAT
        }
        IpAddr::V6(v6) => {
            let segs = v6.segments();
            // ::1 回环、:: 未指定、fc00::/7 ULA、fe80::/10 链路本地
            (segs[0] == 0 && segs[1] == 0 && segs[2] == 0 && segs[3] == 0
                && segs[4] == 0 && segs[5] == 0 && segs[6] == 0
                && (segs[7] == 0 || segs[7] == 1))
                || (segs[0] & 0xfe00) == 0xfc00
                || (segs[0] & 0xffc0) == 0xfe80
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn exts() -> Vec<String> {
        ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx"]
            .iter()
            .map(|s| s.to_string())
            .collect()
    }

    #[test]
    fn test_normal_https_url_passes() {
        let checked = validate("https://example.com/files/report.docx?token=1", &exts()).unwrap();
        assert_eq!(checked.file_ext, "docx");
        assert_eq!(checked.file_name, "report.docx");
    }

    #[test]
    fn test_invalid_urls_rejected() {
        let err = |raw: &str| validate(raw, &exts()).unwrap_err();
        assert!(matches!(err("not a url"), UrlError::Invalid(_)));
        assert!(matches!(err("ftp://example.com/a.docx"), UrlError::Invalid(_)));
        assert!(matches!(err("http://localhost/a.docx"), UrlError::Invalid(_)));
        assert!(matches!(err("http://intranet/a.docx"), UrlError::Invalid(_))); // 无 dot 裸主机名
        assert!(matches!(err("http://127.0.0.1/a.docx"), UrlError::Invalid(_)));
        assert!(matches!(err("http://169.254.169.254/latest/meta-data"), UrlError::Invalid(_)));
        assert!(matches!(err("http://192.168.1.10/a.pdf"), UrlError::Invalid(_)));
        assert!(matches!(err("http://10.0.0.5/a.pdf"), UrlError::Invalid(_)));
        assert!(matches!(err("http://172.16.0.9/a.pdf"), UrlError::Invalid(_)));
        assert!(matches!(err("http://172.31.255.1/a.pdf"), UrlError::Invalid(_)));
        assert!(matches!(err("http://0.0.0.0/a.pdf"), UrlError::Invalid(_)));
        assert!(matches!(err("http://[::1]/a.pdf"), UrlError::Invalid(_)));
        // 无扩展名 / 未识别扩展名
        assert!(matches!(err("https://example.com/noext"), UrlError::Invalid(_)));
        assert!(matches!(err("https://example.com/a.exe"), UrlError::UnsupportedFormat(_)));
    }

    #[test]
    fn test_uppercase_ext_normalized() {
        let checked = validate("https://example.com/REPORT.DOCX", &exts()).unwrap();
        assert_eq!(checked.file_ext, "docx");
    }

    #[test]
    fn test_forbidden_ip_matrix() {
        let forbidden = [
            "127.0.0.1", "127.8.8.8", "10.1.2.3", "172.16.0.1", "172.20.1.1", "172.31.1.1",
            "192.168.0.1", "169.254.169.254", "0.0.0.0", "100.64.0.1", "100.127.255.1",
        ];
        for s in forbidden {
            assert!(is_forbidden_ip(&s.parse().unwrap()), "{s} 应被拒绝");
        }
        let allowed = [
            "8.8.8.8", "172.32.0.1", "172.15.0.1", "192.169.0.1", "100.128.0.1", "11.0.0.1",
        ];
        for s in allowed {
            assert!(!is_forbidden_ip(&s.parse().unwrap()), "{s} 不应被拒绝");
        }
        // IPv6
        assert!(is_forbidden_ip(&"::1".parse().unwrap()));
        assert!(is_forbidden_ip(&"::".parse().unwrap()));
        assert!(is_forbidden_ip(&"fc00::1".parse().unwrap()));
        assert!(is_forbidden_ip(&"fe80::1".parse().unwrap()));
        assert!(!is_forbidden_ip(&"2001:db8::1".parse().unwrap()));
    }

    #[tokio::test]
    async fn test_validate_with_dns_public_domain() {
        // 公网域名（DNS 解析成功且非内网）应通过；失败时多半是环境无外网，跳过
        match validate_with_dns("https://example.com/a.pdf", &exts()).await {
            Ok(checked) => assert_eq!(checked.file_ext, "pdf"),
            Err(UrlError::Invalid(_)) => { /* 无外网环境允许 */ }
            Err(e) => panic!("意外的错误: {e:?}"),
        }
    }

    #[tokio::test]
    async fn test_validate_with_dns_unresolvable() {
        // 无法解析的域名应拒绝
        let err = validate_with_dns("https://no-such-host-abcxyz.invalid/a.pdf", &exts())
            .await
            .unwrap_err();
        assert!(matches!(err, UrlError::Invalid(_)));
    }
}
