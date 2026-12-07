"""worker 配置加载。

默认读取工作目录下的 config.yaml，可用环境变量 CONFIG_PATH 覆盖。
"""

import os
from dataclasses import dataclass, field

import yaml


@dataclass
class RedisConfig:
    host: str = "127.0.0.1"
    port: int = 6379
    db: int = 10
    password: str = ""

    def build_url(self) -> str:
        if self.password:
            return f"redis://:{self.password}@{self.host}:{self.port}/{self.db}"
        return f"redis://{self.host}:{self.port}/{self.db}"


@dataclass
class QueueConfig:
    """转码任务队列配置。"""

    # 待转码任务队列（gateway RPUSH，worker BLPOP）
    transcode_queue: str = "docview:transcode:queue"
    # 转码失败队列（处理失败的任务落入，便于排查/重试）
    dead_queue: str = "docview:transcode:dead"
    # 单进程内并发处理的任务数上限
    concurrency: int = 2
    # 队列消费超时（秒），超时后回到循环顶部检查退出信号
    poll_timeout: int = 5


@dataclass
class WorkerConfig:
    name: str = "doc-view-worker"
    environment: str = "dev"
    redis: RedisConfig = field(default_factory=RedisConfig)
    queue: QueueConfig = field(default_factory=QueueConfig)
    # 转码工作目录（中间产物），用完可清理
    work_dir: str = "./tmp"
    # 日志级别
    log_level: str = "INFO"


def load_config(path: str | None = None) -> WorkerConfig:
    config_path = path or os.environ.get("CONFIG_PATH", "config.yaml")
    if not os.path.exists(config_path):
        return WorkerConfig()

    with open(config_path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    redis_raw = raw.get("redis") or {}
    queue_raw = raw.get("queue") or {}

    return WorkerConfig(
        name=raw.get("name", WorkerConfig.name),
        environment=raw.get("environment", WorkerConfig.environment),
        redis=RedisConfig(
            host=redis_raw.get("host", RedisConfig.host),
            port=int(redis_raw.get("port", RedisConfig.port)),
            db=int(redis_raw.get("db", RedisConfig.db)),
            password=redis_raw.get("password") or "",
        ),
        queue=QueueConfig(
            transcode_queue=queue_raw.get("transcode_queue", QueueConfig.transcode_queue),
            dead_queue=queue_raw.get("dead_queue", QueueConfig.dead_queue),
            concurrency=int(queue_raw.get("concurrency", QueueConfig.concurrency)),
            poll_timeout=int(queue_raw.get("poll_timeout", QueueConfig.poll_timeout)),
        ),
        work_dir=raw.get("work_dir", WorkerConfig.work_dir),
        log_level=str(raw.get("log_level", WorkerConfig.log_level)).upper(),
    )
