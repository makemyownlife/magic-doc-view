//! Redisson 风格分布式锁组件
//!
//! 参考 Java Redisson 的 RLock 实现：
//! - **可重入**：锁值为 Redis Hash，field = owner（`instance_id:lock_instance_id`），
//!   value = 重入计数，加锁/解锁走 `HINCRBY`
//! - **看门狗**：默认租约 30s，持锁期间每 10s（租约/3）自动续期，业务未结束锁不过期；
//!   显式指定 `lease_time` 则不启动看门狗（Redisson 同款语义）
//! - **Pub/Sub 唤醒**：完全释放时 PUBLISH 通知同 channel 上的等待者立即重试抢锁，
//!   订阅失败自动降级为 500ms 轮询
//! - **原子性**：加锁/解锁/续期均为 Lua 脚本，判断持有者与操作在同一原子操作内完成
//!
//! 注意：本组件所有 Redis 命令均使用短生命周期池连接（用完即还），
//! 绝不在 sleep / select 期间持有连接。

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, OnceLock};
use std::time::{Duration, Instant};

use deadpool_redis::redis::aio::PubSub;
use redis24::Script;
use futures_util::StreamExt;
use tokio::sync::Notify;

use crate::core::redis_component::RedisClient;

/// 默认租约时长（看门狗模式），对应 Redisson 的 `lockWatchdogTimeout`
pub const DEFAULT_LEASE_TIME: Duration = Duration::from_secs(30);

/// 看门狗续期间隔 = 租约 / 3（Redisson 语义）
pub const DEFAULT_RENEW_INTERVAL: Duration = Duration::from_secs(10);

/// PubSub 订阅失败后降级轮询的间隔
const POLL_INTERVAL: Duration = Duration::from_millis(500);

/// 加锁脚本：KEYS[1]=锁key ARGV[1]=owner ARGV[2]=租约毫秒
/// 返回 nil=加锁成功（新建或本 owner 重入）；否则返回剩余生存时间(pttl)
static LOCK_SCRIPT: &str = r#"
if redis.call('exists', KEYS[1]) == 0 then
    redis.call('hincrby', KEYS[1], ARGV[1], 1)
    redis.call('pexpire', KEYS[1], ARGV[2])
    return nil
end
if redis.call('hexists', KEYS[1], ARGV[1]) == 1 then
    redis.call('hincrby', KEYS[1], ARGV[1], 1)
    redis.call('pexpire', KEYS[1], ARGV[2])
    return nil
end
return redis.call('pttl', KEYS[1])
"#;

/// 解锁脚本：KEYS[1]=锁key KEYS[2]=通知channel ARGV[1]=owner ARGV[2]=兜底租约毫秒
/// 返回 nil=非持有者；0=重入计数递减（仍持锁）；1=完全释放（DEL + PUBLISH 唤醒等待者）
static UNLOCK_SCRIPT: &str = r#"
if redis.call('hexists', KEYS[1], ARGV[1]) == 0 then
    return nil
end
local counter = redis.call('hincrby', KEYS[1], ARGV[1], -1)
if counter > 0 then
    redis.call('pexpire', KEYS[1], ARGV[2])
    return 0
else
    redis.call('del', KEYS[1])
    redis.call('publish', KEYS[2], ARGV[1])
    return 1
end
"#;

/// 续期脚本：仅当本 owner 仍持有锁时重置租约
/// 返回 1=续期成功；0=锁已丢失（被释放或易主）
static RENEW_SCRIPT: &str = r#"
if redis.call('hexists', KEYS[1], ARGV[1]) == 1 then
    redis.call('pexpire', KEYS[1], ARGV[2])
    return 1
end
return 0
"#;

fn lock_script() -> &'static Script {
    static SCRIPT: OnceLock<Script> = OnceLock::new();
    SCRIPT.get_or_init(|| Script::new(LOCK_SCRIPT))
}

fn unlock_script() -> &'static Script {
    static SCRIPT: OnceLock<Script> = OnceLock::new();
    SCRIPT.get_or_init(|| Script::new(UNLOCK_SCRIPT))
}

fn renew_script() -> &'static Script {
    static SCRIPT: OnceLock<Script> = OnceLock::new();
    SCRIPT.get_or_init(|| Script::new(RENEW_SCRIPT))
}

/// Redisson 风格分布式锁组件
#[derive(Clone)]
pub struct LockComponent {
    redis: Arc<RedisClient>,
    /// 进程级唯一标识（对应 Redisson owner 串的 uuid 部分），构造时生成一次
    instance_id: String,
}

impl LockComponent {
    /// 创建分布式锁组件（instance_id 自动生成 UUIDv4）
    pub fn new(redis: Arc<RedisClient>) -> Self {
        Self {
            redis,
            instance_id: uuid::Uuid::new_v4().to_string(),
        }
    }

    /// 尝试获取分布式锁（可重入）
    ///
    /// - `lock_key`: 锁 key，同时作为 PubSub 通知 channel（Redisson 约定）
    /// - `lock_instance_id`: 任务/协程标识（异步环境无线程 ID，由调用方提供），
    ///   最终 owner = `instance_id:lock_instance_id`
    /// - `wait_time`: 等待时长；`None` = 立即返回（tryLock 语义），抢不到直接放弃
    /// - `lease_time`: `Some(d)` = 固定租约，到期自动释放且**无看门狗**；
    ///   `None` = 看门狗模式（30s 租约，每 10s 续期）
    ///
    /// 成功返回 `Some(guard)`；等待超时/未抢到返回 `None`；Redis 异常返回 `Err`
    pub async fn try_lock(
        &self,
        lock_key: &str,
        lock_instance_id: &str,
        wait_time: Option<Duration>,
        lease_time: Option<Duration>,
    ) -> anyhow::Result<Option<DistributedLockGuard>> {
        let owner = format!("{}:{}", self.instance_id, lock_instance_id);
        let lease_ms = lease_time.unwrap_or(DEFAULT_LEASE_TIME).as_millis() as u64;
        let deadline = wait_time.map(|w| Instant::now() + w);

        // 立即尝试一次（无竞争时零开销）
        if self.try_lock_once(lock_key, &owner, lease_ms).await? {
            log::debug!("加锁成功 key={} owner={}", lock_key, owner);
            return Ok(Some(self.make_guard(lock_key, &owner, lease_time)));
        }
        let Some(deadline) = deadline else {
            log::debug!("未抢到锁且不等待 key={} owner={}", lock_key, owner);
            return Ok(None);
        };
        if Instant::now() >= deadline {
            return Ok(None);
        }

        // Redisson 语义：先订阅 channel 再进重试循环，避免错过唤醒信号。
        // 订阅失败不阻塞业务，降级为轮询等待。
        let channel = lock_key.to_string();
        let mut pubsub: Option<PubSub> = match self.redis.get_pubsub_connection().await {
            Ok(mut p) => match p.subscribe(&channel).await {
                Ok(()) => Some(p),
                Err(e) => {
                    log::warn!("PubSub 订阅失败，降级为轮询等待: {} key={}", e, lock_key);
                    None
                }
            },
            Err(e) => {
                log::warn!("PubSub 连接失败，降级为轮询等待: {} key={}", e, lock_key);
                None
            }
        };

        loop {
            if self.try_lock_once(lock_key, &owner, lease_ms).await? {
                log::debug!("加锁成功（等待后） key={} owner={}", lock_key, owner);
                return Ok(Some(self.make_guard(lock_key, &owner, lease_time)));
            }
            let remaining = deadline.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                log::debug!("等待锁超时 key={} owner={}", lock_key, owner);
                return Ok(None);
            }

            // 在借用作用域内等待唤醒/超时，出作用域后再处理降级
            enum Wake {
                Notified,     // 收到释放通知，立即重试
                StreamClosed, // 订阅流关闭，需降级轮询
                TimedOut,     // 等待超时，重试抢锁
            }
            let wake = match pubsub.as_mut() {
                Some(p) => {
                    // 封顶一个续期间隔，防发布方漏报时死等
                    let wait = remaining.min(DEFAULT_RENEW_INTERVAL);
                    match tokio::time::timeout(wait, p.on_message().next()).await {
                        Ok(Some(_msg)) => {
                            log::debug!("收到锁释放通知 channel={}，重试抢锁", channel);
                            Wake::Notified
                        }
                        Ok(None) => Wake::StreamClosed,
                        Err(_) => Wake::TimedOut,
                    }
                }
                None => {
                    tokio::time::sleep(POLL_INTERVAL.min(remaining)).await;
                    Wake::TimedOut
                }
            };
            if let Wake::StreamClosed = wake {
                log::warn!("PubSub 流关闭，降级为轮询等待 key={}", lock_key);
                pubsub = None;
            }
        }
    }

    /// 执行一次加锁脚本，返回是否成功
    async fn try_lock_once(&self, key: &str, owner: &str, lease_ms: u64) -> anyhow::Result<bool> {
        let mut conn = self.redis.get_connection().await?;
        let result: Option<i64> = lock_script()
            .key(key)
            .arg(owner)
            .arg(lease_ms)
            .invoke_async(&mut conn)
            .await?;
        // nil = 加锁成功；其余为锁被占时的剩余生存时间
        Ok(result.is_none())
    }

    /// 续期：本 owner 仍持锁时重置租约
    async fn renew(&self, key: &str, owner: &str, lease_ms: u64) -> anyhow::Result<bool> {
        let mut conn = self.redis.get_connection().await?;
        let result: i64 = renew_script()
            .key(key)
            .arg(owner)
            .arg(lease_ms)
            .invoke_async(&mut conn)
            .await?;
        Ok(result == 1)
    }

    /// 构造持锁守卫；看门狗模式下同时启动续期任务
    fn make_guard(&self, key: &str, owner: &str, lease_time: Option<Duration>) -> DistributedLockGuard {
        let notify = Arc::new(Notify::new());
        let watch_join = if lease_time.is_none() {
            Some(tokio::spawn(spawn_watchdog(
                self.clone(),
                key.to_string(),
                owner.to_string(),
                DEFAULT_LEASE_TIME.as_millis() as u64,
                notify.clone(),
            )))
        } else {
            None
        };

        DistributedLockGuard {
            component: self.clone(),
            runtime: tokio::runtime::Handle::current(),
            state: Arc::new(GuardState {
                key: key.to_string(),
                owner: owner.to_string(),
                notify,
                watch_join: tokio::sync::Mutex::new(watch_join),
                released: AtomicBool::new(false),
            }),
        }
    }
}

/// 看门狗任务：每 `DEFAULT_RENEW_INTERVAL` 续期一次，锁丢失或被叫停时退出
///
/// 不变式：每轮续期临时从连接池取连接、用完即还，绝不跨 sleep/select 持有连接。
async fn spawn_watchdog(
    component: LockComponent,
    key: String,
    owner: String,
    lease_ms: u64,
    notify: Arc<Notify>,
) {
    loop {
        tokio::select! {
            _ = notify.notified() => break, // release 主动叫停
            _ = tokio::time::sleep(DEFAULT_RENEW_INTERVAL) => {}
        }
        match component.renew(&key, &owner, lease_ms).await {
            Ok(true) => {}
            Ok(false) => {
                log::warn!("锁已丢失(被释放或易主)，看门狗退出 key={} owner={}", key, owner);
                break;
            }
            Err(e) => {
                // 网络抖动不放弃，下一轮重试；租约期内多次失败才会真正丢锁
                log::error!("锁续期失败，下一轮重试: {} key={} owner={}", e, key, owner);
            }
        }
    }
}

/// Guard 内部共享状态（Arc 包装，便于 Drop 时整体 move 进兜底释放任务）
struct GuardState {
    key: String,
    owner: String,
    notify: Arc<Notify>,
    watch_join: tokio::sync::Mutex<Option<tokio::task::JoinHandle<()>>>,
    released: AtomicBool,
}

/// 持锁守卫：持有期间锁有效，`Drop` 时兜底异步释放
///
/// 推荐显式调用 [`DistributedLockGuard::release`]；忘记调用时 `Drop` 会
/// 用加锁时保存的 runtime Handle spawn 一个兜底释放任务并打 warn 日志。
pub struct DistributedLockGuard {
    component: LockComponent,
    runtime: tokio::runtime::Handle,
    state: Arc<GuardState>,
}

impl DistributedLockGuard {
    /// 显式释放锁（推荐）：重入计数 -1，归零则 DEL + PUBLISH 唤醒等待者
    pub async fn release(self) -> anyhow::Result<()> {
        let fully_released = self.do_unlock().await?;
        if fully_released {
            log::debug!("锁已完全释放 key={} owner={}", self.state.key, self.state.owner);
        }
        Ok(())
    }

    /// 是否已释放（含看门狗发现锁丢失的情况）
    pub fn is_released(&self) -> bool {
        self.state.released.load(Ordering::SeqCst)
    }

    /// 幂等解锁：停看门狗 + 执行解锁脚本，返回是否完全释放
    async fn do_unlock(&self) -> anyhow::Result<bool> {
        if self.state.released.swap(true, Ordering::SeqCst) {
            return Ok(false);
        }
        self.stop_watchdog().await;

        let mut conn = self.component.redis.get_connection().await?;
        let result: Option<i64> = unlock_script()
            .key(&self.state.key) // KEYS[1] 锁 key
            .key(&self.state.key) // KEYS[2] 通知 channel（与锁 key 同名，Redisson 约定）
            .arg(&self.state.owner)
            .arg(DEFAULT_LEASE_TIME.as_millis() as u64)
            .invoke_async(&mut conn)
            .await?;

        if result.is_none() {
            // 脚本返回 nil：非持有者（锁已被释放或易主）
            log::warn!("解锁失败：非锁持有者 key={} owner={}", self.state.key, self.state.owner);
            return Ok(false);
        }
        Ok(result == Some(1))
    }

    /// 停掉看门狗：notify 叫停 + abort 兜底（丢失唤醒也无碍，renew 返回 0 自然退出）
    async fn stop_watchdog(&self) {
        self.state.notify.notify_waiters();
        let mut join = self.state.watch_join.lock().await;
        if let Some(handle) = join.take() {
            handle.abort();
        }
    }
}

impl Drop for DistributedLockGuard {
    fn drop(&mut self) {
        if self.state.released.load(Ordering::SeqCst) {
            return;
        }
        log::warn!(
            "DistributedLockGuard 未显式 release，走 Drop 兜底异步释放 key={} owner={}",
            self.state.key,
            self.state.owner
        );
        // Drop 是同步的：把状态整体 move 进 spawn 的兜底任务异步释放
        let state = Arc::clone(&self.state);
        let component = self.component.clone();
        self.runtime.spawn(async move {
            state.notify.notify_waiters();
            let mut join = state.watch_join.lock().await;
            if let Some(handle) = join.take() {
                handle.abort();
            }
            drop(join);

            let mut conn = match component.redis.get_connection().await {
                Ok(c) => c,
                Err(e) => {
                    log::error!("Drop 兜底释放取连接失败: {} key={}", e, state.key);
                    return;
                }
            };
            let result: Result<Option<i64>, _> = unlock_script()
                .key(&state.key) // KEYS[1] 锁 key
                .key(&state.key) // KEYS[2] 通知 channel（与锁 key 同名，Redisson 约定）
                .arg(&state.owner)
                .arg(DEFAULT_LEASE_TIME.as_millis() as u64)
                .invoke_async(&mut conn)
                .await;
            match result {
                Ok(Some(1)) => log::debug!("Drop 兜底释放完成 key={} owner={}", state.key, state.owner),
                Ok(_) => log::warn!("Drop 兜底释放未完全释放锁 key={} owner={}", state.key, state.owner),
                Err(e) => log::error!("Drop 兜底释放失败: {} key={} owner={}", e, state.key, state.owner),
            }
            state.released.store(true, Ordering::SeqCst);
        });
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;
    use std::time::Duration;

    use super::*;

    // ---------- 纯逻辑测试（无需 Redis） ----------

    #[test]
    fn test_script_constants_shape() {
        for script in [LOCK_SCRIPT, UNLOCK_SCRIPT, RENEW_SCRIPT] {
            assert!(script.contains("hexists"), "脚本应校验持有者");
            assert!(script.contains("pexpire"), "脚本应重置租约");
        }
        assert!(LOCK_SCRIPT.contains("hincrby") && LOCK_SCRIPT.contains("exists"));
        assert!(UNLOCK_SCRIPT.contains("publish") && UNLOCK_SCRIPT.contains("del"));
    }

    #[test]
    fn test_renew_interval_is_lease_over_three() {
        assert_eq!(DEFAULT_LEASE_TIME / 3, DEFAULT_RENEW_INTERVAL);
    }

    #[test]
    fn test_instance_id_is_uuid() {
        let client = Arc::new(RedisClient::new("redis://127.0.0.1/").unwrap());
        let lock = LockComponent::new(client);
        assert_eq!(lock.instance_id.len(), 36); // UUIDv4 标准长度
        let lock2 = lock.clone();
        assert_eq!(lock.instance_id, lock2.instance_id, "Clone 应共享同一 instance_id");
    }

    // ---------- 离线异步测试（无真实 Redis，验证错误传播路径） ----------

    #[tokio::test]
    async fn test_try_lock_error_when_redis_unreachable() {
        // deadpool 建池不主动建连，端口 1 连接必然被拒
        let client = Arc::new(RedisClient::new("redis://127.0.0.1:1/").unwrap());
        let lock = LockComponent::new(client);
        let result = lock
            .try_lock("test:lock", "task", None, None)
            .await;
        assert!(result.is_err(), "Redis 不可达时应返回 Err");
    }

    // ---------- 集成测试（需真实 Redis） ----------

    async fn real_redis_lock() -> LockComponent {
        let client = Arc::new(RedisClient::new("redis://127.0.0.1:6379/15").unwrap());
        LockComponent::new(client)
    }

    /// 检查 key 是否存在（锁值为 Hash，不能用 GET 判断）
    async fn key_exists(client: &Arc<RedisClient>, key: &str) -> bool {
        let mut conn = client.get_connection().await.unwrap();
        let n: i64 = deadpool_redis::redis::cmd("EXISTS")
            .arg(key)
            .query_async(&mut conn)
            .await
            .unwrap();
        n == 1
    }

    #[tokio::test]
    #[ignore] // 需要真实的Redis服务才能运行
    async fn test_lock_mutual_exclusion() {
        let lock_a = real_redis_lock().await;
        let lock_b = real_redis_lock().await;
        let key = "test:lock:mutex";

        let guard = lock_a.try_lock(key, "task", None, None).await.unwrap().expect("A 应加锁成功");
        // B 不同实例抢同一把锁，不等待 → None
        let none = lock_b.try_lock(key, "task", None, None).await.unwrap();
        assert!(none.is_none(), "互斥：B 不应抢到 A 持有的锁");

        guard.release().await.unwrap();
        let again = lock_b.try_lock(key, "task", None, None).await.unwrap();
        assert!(again.is_some(), "A 释放后 B 应能抢到锁");
        again.unwrap().release().await.unwrap();
    }

    #[tokio::test]
    #[ignore] // 需要真实的Redis服务才能运行
    async fn test_reentrant_lock() {
        let lock = real_redis_lock().await;
        let key = "test:lock:reentrant";

        let g1 = lock.try_lock(key, "task", None, None).await.unwrap().expect("首次加锁");
        let g2 = lock.try_lock(key, "task", None, None).await.unwrap().expect("重入加锁");
        drop(g1);
        drop(g2); // 兜底 Drop 各递减一次，计数归零应删除锁
        tokio::time::sleep(Duration::from_millis(100)).await; // 等 Drop 兜底任务跑完

        let g3 = lock.try_lock(key, "task", None, None).await.unwrap();
        assert!(g3.is_some(), "计数归零后应可重新加锁");
        g3.unwrap().release().await.unwrap();
    }

    #[tokio::test]
    #[ignore] // 需要真实的Redis服务才能运行
    async fn test_watchdog_renewal() {
        let lock = real_redis_lock().await;
        let key = "test:lock:watchdog";
        let client = lock.redis.clone();

        let guard = lock.try_lock(key, "task", None, None).await.unwrap().expect("加锁成功");
        // 租约 30s，若看门狗未续期，等 12s 后键应仍在（首轮续期发生在第 10s）
        tokio::time::sleep(Duration::from_secs(12)).await;
        assert!(key_exists(&client, key).await, "看门狗应已续期，锁仍在");

        guard.release().await.unwrap();
        assert!(!key_exists(&client, key).await, "释放后锁应删除");
    }

    #[tokio::test]
    #[ignore] // 需要真实的Redis服务才能运行
    async fn test_fixed_lease_expires() {
        let lock = real_redis_lock().await;
        let key = "test:lock:fixed_lease";
        let client = lock.redis.clone();

        // 固定 2s 租约：无看门狗，到期自动释放
        let guard = lock.try_lock(key, "task", None, Some(Duration::from_secs(2)))
            .await.unwrap().expect("加锁成功");
        drop(guard); // 故意不 release，验证租约到期

        tokio::time::sleep(Duration::from_secs(3)).await;
        assert!(!key_exists(&client, key).await, "固定租约到期后锁应自动释放");
    }

    #[tokio::test]
    #[ignore] // 需要真实的Redis服务才能运行
    async fn test_pubsub_wake_waiter() {
        let lock_a = real_redis_lock().await;
        let lock_b = real_redis_lock().await;
        let key = "test:lock:pubsub";

        let guard = lock_a.try_lock(key, "task", None, None).await.unwrap().expect("A 加锁");
        let key_owned = key.to_string();
        let waiter = tokio::spawn(async move {
            let start = Instant::now();
            let g = lock_b.try_lock(&key_owned, "task", Some(Duration::from_secs(5)), None)
                .await.expect("等待抢锁不报错")
                .expect("B 应在 A 释放后抢到锁");
            let released = g.is_released();
            (g, released, start.elapsed())
        });

        tokio::time::sleep(Duration::from_millis(200)).await; // 确保 B 已订阅
        guard.release().await.unwrap();

        let (g, released, elapsed) = waiter.await.unwrap();
        assert!(!released, "B 抢到的锁应处于持有状态");
        g.release().await.unwrap();
        assert!(elapsed < Duration::from_secs(2), "PubSub 应即时唤醒（耗时 {:?}），而非等满轮询间隔", elapsed);
    }
}
