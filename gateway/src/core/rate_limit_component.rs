use crate::core::redis_component::RedisClient;
use anyhow::Result;
use std::collections::HashMap;
use std::sync::Arc;

/// 限流组件
///
/// 使用 Redis 实现分布式限流，支持每个用户在每个场景的并发限制
#[derive(Clone)]
pub struct RateLimiterComponent {
    redis: Arc<RedisClient>,
    scene_limits: HashMap<String, u32>,
}

impl RateLimiterComponent {
    /// 创建限流组件
    pub fn new(redis: Arc<RedisClient>, scene_limits: HashMap<String, u32>) -> Self {
        Self {
            redis,
            scene_limits,
        }
    }

    /// 检查并增加用户在指定场景的计数
    ///
    /// # 参数
    /// - `scene_id`: 场景ID
    /// - `user_id`: 用户ID
    ///
    /// # 返回
    /// - `Ok(true)`: 允许操作
    /// - `Ok(false)`: 达到并发限制
    /// - `Err(e)`: Redis 错误
    pub async fn try_acquire(&self, scene_id: &str, user_id: &str) -> Result<bool> {
        // 根据场景获取限制，默认限制为 1
        let max_concurrent = self.scene_limits
            .get(scene_id)
            .copied()
            .unwrap_or(1);

        let key = format!("{}:concurrent:{}", scene_id, user_id);

        // 获取当前计数
        let current_count: Option<String> = self.redis.get_value(&key).await?;

        let count: u32 = match current_count {
            Some(c) => c.parse().unwrap_or(0),
            None => 0,
        };

        // 检查是否达到限制
        if count >= max_concurrent {
            log::warn!("用户 {} 场景 {} 并发达到限制: {}/{}",
                user_id, scene_id, count, max_concurrent);
            return Ok(false);
        }

        // 增加计数
        let new_count = count + 1;
        self.redis.set(&key, &new_count.to_string()).await?;

        log::info!("用户 {} 场景 {} 计数增加: {}", user_id, scene_id, new_count);

        Ok(true)
    }

    /// 释放用户在指定场景的计数
    ///
    /// # 参数
    /// - `scene_id`: 场景ID
    /// - `user_id`: 用户ID
    pub async fn release(&self, scene_id: &str, user_id: &str) -> Result<()> {
        let key = format!("{}:concurrent:{}", scene_id, user_id);

        // 获取当前计数
        let current_count: Option<String> = self.redis.get_value(&key).await?;

        let count: u32 = match current_count {
            Some(c) => c.parse().unwrap_or(0),
            None => 0,
        };

        // 计数已为 0，直接返回
        if count == 0 {
            return Ok(());
        }

        // 减少计数
        let new_count = count - 1;
        if new_count == 0 {
            // 计数为 0 时删除 key
            self.redis.del(&key).await?;
        } else {
            self.redis.set(&key, &new_count.to_string()).await?;
        }

        log::info!("用户 {} 场景 {} 计数减少: {}", user_id, scene_id, new_count);

        Ok(())
    }

    /// 获取用户在指定场景的当前计数
    ///
    /// # 参数
    /// - `scene_id`: 场景ID
    /// - `user_id`: 用户ID
    ///
    /// # 返回
    /// 当前并发数
    pub async fn get_count(&self, scene_id: &str, user_id: &str) -> Result<u32> {
        let key = format!("{}:concurrent:{}", scene_id, user_id);

        let current_count: Option<String> = self.redis.get_value(&key).await?;

        let count: u32 = match current_count {
            Some(c) => c.parse().unwrap_or(0),
            None => 0,
        };

        Ok(count)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_rate_limiter_creation() {
        // 这个测试仅用于演示，实际测试需要真实的 Redis 连接
        let _ = "RateLimiter tests require Redis connection";
    }
}
