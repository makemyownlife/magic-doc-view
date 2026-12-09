"""Worker 配置加载。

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
class OfficeConfig:
    """LibreOffice 进程管理配置。

    当前后端采用“任务级独立进程”：每次转换启动一个 soffice，并使用独立
    UserInstallation。``pool_size`` 是 Office 转换槽位数，PDF 直通不占槽位。
    后续接入 UNO/unoserver 常驻池时只需替换 OfficeComponent 实现。
    """

    executable: str = "soffice"
    pool_size: int = 2
    # 排队等待槽位的超时：超过即任务失败（状态回写 failed），避免任务在
    # semaphore 上无限挂起（状态已写 transcoding 但实际在排队，停止时也无法及时退出）
    queue_timeout_secs: int = 60
    startup_timeout_secs: int = 15
    task_timeout_secs: int = 300
    shutdown_grace_secs: int = 5
    validate_on_start: bool = True


@dataclass
class TranscodeConfig:
    """转码业务配置。

    status key / 队列名与 gateway/config.yaml 的 doc 段为同一契约，改动需同步另一侧。
    """

    # 转码产物目录（与 gateway 共享；产物按 {url_sha256 或 task_id}.pdf 命名，gateway 按同名推导读取）
    output_dir: str = "./data/preview"
    # 下载大小上限（MB），超限中断删除
    download_max_mb: int = 50
    # 下载总超时（秒）
    download_timeout_secs: int = 60
    # 状态回写 key 前缀：{prefix}{task_id}
    status_key_prefix: str = "docview:task:"
    # 状态 TTL（秒，7 天）
    status_ttl_secs: int = 604800


@dataclass
class HttpConfig:
    """HTTP 直转接口配置（上传文档 → 同步转 PDF → 下载，不经 Redis 队列）。

    与队列消费共用同一个 OfficeComponent，转换槽位彼此竞争；``concurrency`` 大时
    直转请求会占满槽位导致队列任务排队，按需调大 ``office.pool_size``。
    """

    # 监听地址；容器内需监听 0.0.0.0 才能被宿主机访问
    host: str = "0.0.0.0"
    port: int = 8095
    # 是否随 worker 启动 HTTP 服务（只做队列消费时可关掉）
    enabled: bool = True
    # 上传大小上限（MB），与队列链路 download_max_mb 对齐
    upload_max_mb: int = 50


@dataclass
class WorkerConfig:
    name: str = "doc-view-worker"
    environment: str = "dev"
    redis: RedisConfig = field(default_factory=RedisConfig)
    queue: QueueConfig = field(default_factory=QueueConfig)
    office: OfficeConfig = field(default_factory=OfficeConfig)
    transcode: TranscodeConfig = field(default_factory=TranscodeConfig)
    http: HttpConfig = field(default_factory=HttpConfig)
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
    office_raw = raw.get("office") or {}
    transcode_raw = raw.get("transcode") or {}
    http_raw = raw.get("http") or {}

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
        office=OfficeConfig(
            executable=str(office_raw.get("executable", OfficeConfig.executable)),
            pool_size=max(1, int(office_raw.get("pool_size", OfficeConfig.pool_size))),
            startup_timeout_secs=max(
                1,
                int(office_raw.get("startup_timeout_secs", OfficeConfig.startup_timeout_secs)),
            ),
            task_timeout_secs=max(
                1,
                int(
                    office_raw.get(
                        "task_timeout_secs",
                        # 兼容旧版 transcode.soffice_timeout_secs 配置。
                        transcode_raw.get("soffice_timeout_secs", OfficeConfig.task_timeout_secs),
                    )
                ),
            ),
            shutdown_grace_secs=max(
                0,
                int(office_raw.get("shutdown_grace_secs", OfficeConfig.shutdown_grace_secs)),
            ),
            validate_on_start=bool(
                office_raw.get("validate_on_start", OfficeConfig.validate_on_start)
            ),
        ),
        transcode=TranscodeConfig(
            output_dir=transcode_raw.get("output_dir", TranscodeConfig.output_dir),
            download_max_mb=int(transcode_raw.get("download_max_mb", TranscodeConfig.download_max_mb)),
            download_timeout_secs=int(
                transcode_raw.get("download_timeout_secs", TranscodeConfig.download_timeout_secs)
            ),
            status_key_prefix=transcode_raw.get(
                "status_key_prefix", TranscodeConfig.status_key_prefix
            ),
            status_ttl_secs=int(transcode_raw.get("status_ttl_secs", TranscodeConfig.status_ttl_secs)),
        ),
        http=HttpConfig(
            host=http_raw.get("host", HttpConfig.host),
            port=int(http_raw.get("port", HttpConfig.port)),
            enabled=bool(http_raw.get("enabled", HttpConfig.enabled)),
            upload_max_mb=int(http_raw.get("upload_max_mb", HttpConfig.upload_max_mb)),
        ),
        work_dir=raw.get("work_dir", WorkerConfig.work_dir),
        log_level=str(raw.get("log_level", WorkerConfig.log_level)).upper(),
    )
