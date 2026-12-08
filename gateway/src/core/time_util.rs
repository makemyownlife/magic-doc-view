//! 时间工具：北京时间挂钟
//!
//! 全部时间戳字段统一由 Rust 侧生成后写入数据库（见 schema.rs 头部约定），
//! 禁止依赖数据库 `DEFAULT CURRENT_TIMESTAMP` / `ON UPDATE`。

use chrono::{FixedOffset, Utc};

/// 北京时间固定偏移（+08:00）
const CN_OFFSET_HOURS: i32 = 8;

/// 当前北京时间挂钟，格式 `%Y-%m-%d %H:%M:%S`
///
/// 显式使用 `+08:00` 固定偏移，不依赖宿主机 TZ（容器内虽设 Asia/Shanghai，
/// 本地开发环境不保证）。与 MySQL 会话时区 `+08:00`（config_component 校验）
/// 保持同一口径。
pub fn now_cn() -> String {
    let offset = FixedOffset::east_opt(CN_OFFSET_HOURS * 3600).expect("固定偏移 +08:00 合法");
    Utc::now().with_timezone(&offset).format("%Y-%m-%d %H:%M:%S").to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_now_cn_format() {
        let now = now_cn();
        // 长度与分隔符符合 %Y-%m-%d %H:%M:%S
        assert_eq!(now.len(), 19);
        assert_eq!(now.as_bytes()[4], b'-');
        assert_eq!(now.as_bytes()[7], b'-');
        assert_eq!(now.as_bytes()[10], b' ');
        assert_eq!(now.as_bytes()[13], b':');
        // 可被同格式反解析（round-trip 校验合法时间）
        let parsed =
            chrono::NaiveDateTime::parse_from_str(&now, "%Y-%m-%d %H:%M:%S").expect("合法时间");
        assert_eq!(parsed.format("%Y-%m-%d %H:%M:%S").to_string(), now);
    }
}
