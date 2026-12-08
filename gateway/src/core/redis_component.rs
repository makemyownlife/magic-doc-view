use deadpool_redis::{Config, Pool, Runtime, redis::AsyncCommands};


/// Redis客户端（使用连接池）
pub struct RedisClient {
    pool: Pool,
    /// 原生 Redis Client（与 pool 同源地址），专用于 PubSub 独立连接：
    /// 连接池内的多路复用连接不支持 SUBSCRIBE
    pubsub_client: deadpool_redis::redis::Client,
}

impl RedisClient {
    /// 创建新的 Redis 客户端（使用连接池和默认配置）
    ///
    /// # 参数
    /// - `url`: Redis 连接 URL，如 "redis://127.0.0.1/"
    ///
    /// # 连接池配置
    /// deadpool-redis 支持通过连接字符串参数配置连接池：
    /// - `pool.max_size`: 最大连接数
    /// - `pool.min_idle`: 最小空闲连接数
    /// - `pool.connect_timeout`: 连接超时时间（秒）
    /// - `pool.wait_timeout`: 等待连接超时时间（秒）
    /// - `pool.recycle_timeout`: 连接回收超时时间（秒）
    ///
    /// # 示例
    /// ```ignore
    /// // 使用默认配置
    /// let client = RedisClient::new("redis://127.0.0.1/")?;
    ///
    /// // 自定义连接池配置
    /// let client = RedisClient::new("redis://127.0.0.1/?pool.max_size=20&pool.wait_timeout=10")?;
    /// ```
    pub fn new(url: &str) -> anyhow::Result<Self> {
        let cfg = Config::from_url(url);
        let pool = cfg.create_pool(Some(Runtime::Tokio1))?;
        let pubsub_client = Self::open_pubsub_client(url)?;
        Ok(Self { pool, pubsub_client })
    }

    /// 从连接 URL 构造原生 Redis Client（用于 PubSub）
    ///
    /// 连接字符串可能带 `?pool.max_size=...` 等连接池参数，
    /// 原生 Client::open 不识别这些参数，需剥掉查询串
    fn open_pubsub_client(url: &str) -> anyhow::Result<deadpool_redis::redis::Client> {
        let base = url.split('?').next().unwrap_or(url);
        Ok(deadpool_redis::redis::Client::open(base)?)
    }

    /// 从自定义 deadpool-redis 配置创建 Redis 客户端
    ///
    /// # 参数
    /// - `config`: deadpool-redis 配置对象
    ///
    /// # 连接池配置
    /// deadpool-redis 支持完整的连接池配置，包括：
    /// - 最大连接数 (max_size)
    /// - 超时设置 (create_timeout, wait_timeout, recycle_timeout)
    /// - 队列模式 (FIFO/LIFO)
    ///
    /// # 示例
    /// ```ignore
    /// use deadpool_redis::{Config, Runtime};
    /// use douyin_gateway::core::redis_service::RedisClient;
    ///
    /// // 创建自定义配置
    /// let mut cfg = Config::from_url("redis://127.0.0.1/");
    ///
    /// // 注意：deadpool-redis 0.14 版本中，PoolConfig 是私有结构
    /// // 连接池配置通常通过连接字符串参数或默认值控制
    /// // 高级配置可能需要使用 deadpool-redis 的私有 API
    ///
    /// let client = RedisClient::from_config(cfg)?;
    /// ```
    pub fn from_config(config: Config) -> anyhow::Result<Self> {
        let pool = config.create_pool(Some(Runtime::Tokio1))?;
        let pubsub_client = Self::open_pubsub_client(config.url.as_deref().unwrap_or_default())?;
        Ok(Self { pool, pubsub_client })
    }

    /// 从连接池获取连接
    pub async fn get_connection(&self) -> anyhow::Result<deadpool_redis::Connection> {
        Ok(self.pool.get().await?)
    }

    /// 获取专用 PubSub 连接（独立于连接池，多路复用连接不支持订阅）
    pub async fn get_pubsub_connection(&self) -> anyhow::Result<deadpool_redis::redis::aio::PubSub> {
        let conn = self.pubsub_client.get_async_connection().await?;
        Ok(conn.into_pubsub())
    }

    /// 设置键值对
    pub async fn set(&self, key: &str, value: &str) -> anyhow::Result<()> {
        let mut conn = self.get_connection().await?;
        let _: () = conn.set(key, value).await?;
        Ok(())
    }

    /// 获取键对应的值
    pub async fn get(&self, key: &str) -> anyhow::Result<String> {
        let mut conn = self.get_connection().await?;
        let value: String = conn.get(key).await?;
        Ok(value)
    }

    /// 删除键
    pub async fn del(&self, key: &str) -> anyhow::Result<()> {
        let mut conn = self.get_connection().await?;
        let _: () = conn.del(key).await?;
        Ok(())
    }

    /// 设置键值对并指定过期时间（秒）
    pub async fn set_ex(&self, key: &str, value: &str, seconds: u64) -> anyhow::Result<()> {
        let mut conn = self.get_connection().await?;
        let _: () = conn.set_ex(key, value, seconds).await?;
        Ok(())
    }

    /// 获取键对应的值（返回Option）
    pub async fn get_value(&self, key: &str) -> anyhow::Result<Option<String>> {
        let mut conn = self.get_connection().await?;
        let value: Option<String> = conn.get(key).await?;
        Ok(value)
    }

    /// 向队列右侧推送元素（RPUSH）
    pub async fn rpush(&self, queue_name: &str, value: &str) -> anyhow::Result<u64> {
        let mut conn = self.get_connection().await?;
        let count: u64 = conn.rpush(queue_name, value).await?;
        Ok(count)
    }

    /// 从队列左侧弹出元素（LPOP）
    pub async fn lpop(&self, queue_name: &str) -> anyhow::Result<Option<String>> {
        let mut conn = self.get_connection().await?;
        let value: Option<String> = conn.lpop(queue_name, None).await?;
        Ok(value)
    }

    /// 向有序集合添加成员并指定分数（ZADD）
    pub async fn zadd(&self, key: &str, score: f64, member: &str) -> anyhow::Result<()> {
        let mut conn = self.get_connection().await?;
        let _: () = conn.zadd(key, member, score).await?;
        Ok(())
    }

    /// 按分数升序取有序集合区间成员（ZRANGE，含 start/stop 两端）
    pub async fn zrange(&self, key: &str, start: isize, stop: isize) -> anyhow::Result<Vec<String>> {
        let mut conn = self.get_connection().await?;
        let members: Vec<String> = conn.zrange(key, start, stop).await?;
        Ok(members)
    }

    /// 移除有序集合中的成员（ZREM，成员不存在时静默成功）
    pub async fn zrem(&self, key: &str, member: &str) -> anyhow::Result<()> {
        let mut conn = self.get_connection().await?;
        let _: () = conn.zrem(key, member).await?;
        Ok(())
    }

    /// 设置键的过期时间（秒；键不存在时静默成功）
    pub async fn expire(&self, key: &str, seconds: u64) -> anyhow::Result<()> {
        let mut conn = self.get_connection().await?;
        let _: () = conn.expire(key, seconds as i64).await?;
        Ok(())
    }

    /// 仅当键已存在时设置值并指定过期时间（SET key val EX sec XX）。
    ///
    /// 返回是否写入成功：键不存在（已被删除/驱逐）时返回 false 且不写入。
    /// 用于并发场景下的回写，避免把已被删除的键复活。
    pub async fn set_ex_if_exists(
        &self,
        key: &str,
        value: &str,
        seconds: u64,
    ) -> anyhow::Result<bool> {
        let mut conn = self.get_connection().await?;
        let written: Option<String> = deadpool_redis::redis::cmd("SET")
            .arg(key)
            .arg(value)
            .arg("EX")
            .arg(seconds)
            .arg("XX")
            .query_async(&mut conn)
            .await?;
        Ok(written.is_some())
    }

    /// 执行 Lua 脚本并返回字符串列表结果
    pub(crate) async fn eval_script_strings(
        &self,
        script: &str,
        num_keys: usize,
        keys: &[&str],
        args: &[&str],
    ) -> anyhow::Result<Vec<String>> {
        let mut conn = self.get_connection().await?;
        let mut cmd = deadpool_redis::redis::cmd("EVAL");
        cmd.arg(script).arg(num_keys);
        for key in keys {
            cmd.arg(key);
        }
        for arg in args {
            cmd.arg(arg);
        }
        let result: Vec<String> = cmd.query_async(&mut conn).await?;
        Ok(result)
    }
}

// 陈旧的 `pub type AppState = Arc<RedisClient>` 别名已删除：
// 应用状态以 db_component::AppState 结构体为准（redis/db/rate_limiter/doc_config）。
