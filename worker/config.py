"""worker 配置加载。

默认读取工作目录下的 config.yaml，可用环境变量 CONFIG_PATH 覆盖。
"""

# 注解延迟求值：`str | None` 语法部署环境 3.11 可用，本地 3.9 跑测试也不报错
from __future__ import annotations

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
class TranscodeConfig:
    """转码业务配置。

    status key / 队列名与 gateway/config.yaml 的 doc 段为同一契约，改动需同步另一侧。
    """

    # 转码产物目录（与 gateway 共享；gateway 读 {output_dir}/{task_id}.pdf 下发）
    output_dir: str = "./data/preview"
    # 下载大小上限（MB），超限中断删除
    download_max_mb: int = 50
    # 下载总超时（秒）
    download_timeout_secs: int = 60
    # 单次 soffice 转码超时（秒），对齐 kkFileView 5 分钟量级
    soffice_timeout_secs: int = 300
    # 状态回写 key 前缀：{prefix}{task_id}
    status_key_prefix: str = "docview:task:"
    # 状态 TTL（秒，7 天）
    status_ttl_secs: int = 604800


@dataclass
class WorkerConfig:
    name: str = "doc-view-worker"
    environment: str = "dev"
    redis: RedisConfig = field(default_factory=RedisConfig)
    queue: QueueConfig = field(default_factory=QueueConfig)
    transcode: TranscodeConfig = field(default_factory=TranscodeConfig)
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
    transcode_raw = raw.get("transcode") or {}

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
        transcode=TranscodeConfig(
            output_dir=transcode_raw.get("output_dir", TranscodeConfig.output_dir),
            download_max_mb=int(transcode_raw.get("download_max_mb", TranscodeConfig.download_max_mb)),
            download_timeout_secs=int(
                transcode_raw.get("download_timeout_secs", TranscodeConfig.download_timeout_secs)
            ),
            soffice_timeout_secs=int(
                transcode_raw.get("soffice_timeout_secs", TranscodeConfig.soffice_timeout_secs)
            ),
            status_key_prefix=transcode_raw.get(
                "status_key_prefix", TranscodeConfig.status_key_prefix
            ),
            status_ttl_secs=int(transcode_raw.get("status_ttl_secs", TranscodeConfig.status_ttl_secs)),
        ),
        work_dir=raw.get("work_dir", WorkerConfig.work_dir),
        log_level=str(raw.get("log_level", WorkerConfig.log_level)).upper(),
    )
