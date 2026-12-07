pub mod hello_world_task;

use sea_orm::DatabaseConnection;
use std::sync::Arc;

use crate::core::redis_component::RedisClient;

/// 初始化定时任务（需在数据库与 Redis 连接创建后调用）
pub fn init_jobs(db: Arc<DatabaseConnection>, redis: Arc<RedisClient>) {
    // 启动 Hello World 定时任务（示例，可删除）
    hello_world_task::start_hello_world_job(None);

    // TODO: 在此启动文档预览相关的定时任务（如过期预览缓存清理、转码任务超时重试等）

    log::info!("定时任务已初始化");
}
