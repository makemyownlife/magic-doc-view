"""Worker 配置加载。

默认读取工作目录下的 config.yaml，可用环境变量 CONFIG_PATH 覆盖。
约定：所有配置值显式写在配置文件里，代码与数据类不设默认值兜底——
缺文件或缺键直接报错退出，避免带着隐式错误配置（如静默连到本机 Redis）跑起来。
"""

# 注解延迟求值：`str | None` 语法部署环境 3.11 可用，本地 3.9 跑测试也不报错
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import yaml


class ConfigError(Exception):
    """配置文件缺失或配置键缺失，启动期直接失败。"""


@dataclass
class RedisConfig:
    # 与 gateway 共用同一实例与库号（转码任务队列所在），改动需同步 gateway 侧
    host: str
    port: int
    db: int
    password: str

    def build_url(self) -> str:
        if self.password:
            return f"redis://:{self.password}@{self.host}:{self.port}/{self.db}"
        return f"redis://{self.host}:{self.port}/{self.db}"


@dataclass
class QueueConfig:
    """转码任务队列配置。"""

    # 待转码任务队列（gateway RPUSH，worker BLPOP）
    transcode_queue: str
    # 转码失败队列（处理失败的任务落入，便于排查/重试）
    dead_queue: str
    # 单进程内并发处理的任务数上限
    concurrency: int
    # 队列消费超时（秒），超时后回到循环顶部检查退出信号
    poll_timeout: int


@dataclass
class OfficeConfig:
    """LibreOffice 进程管理配置。

    当前后端采用“任务级独立进程”：每次转换启动一个 soffice，并使用独立
    UserInstallation。``pool_size`` 是 Office 转换槽位数，PDF 直通不占槽位。
    后续接入 UNO/unoserver 常驻池时只需替换 OfficeComponent 实现。
    """

    executable: str
    pool_size: int
    # 排队等待槽位的超时：超过即任务失败（状态回写 failed），避免任务在
    # semaphore 上无限挂起（状态已写 transcoding 但实际在排队，停止时也无法及时退出）
    queue_timeout_secs: int
    startup_timeout_secs: int
    task_timeout_secs: int
    shutdown_grace_secs: int
    validate_on_start: bool


@dataclass
class TranscodeConfig:
    """转码业务配置。

    status key / 队列名与 gateway/config.yaml 的 doc 段为同一契约，改动需同步另一侧。
    """

    # 转码产物目录（与 gateway 共享；产物按 {url_sha256 或 task_id}.pdf 命名，gateway 按同名推导读取）
    output_dir: str
    # 下载大小上限（MB），超限中断删除
    download_max_mb: int
    # 下载总超时（秒）
    download_timeout_secs: int
    # 状态回写 key 前缀：{prefix}{task_id}
    status_key_prefix: str
    # 状态 TTL（秒，7 天）
    status_ttl_secs: int


@dataclass
class HttpConfig:
    """HTTP 直转接口配置（上传文档 → 同步转 PDF → 下载，不经 Redis 队列）。

    与队列消费共用同一个 OfficeComponent，转换槽位彼此竞争；``concurrency`` 大时
    直转请求会占满槽位导致队列任务排队，按需调大 ``office.pool_size``。
    """

    # 监听地址；容器内需监听 0.0.0.0 才能被宿主机访问
    host: str
    port: int
    # 是否随 worker 启动 HTTP 服务（只做队列消费时可关掉）
    enabled: bool
    # 上传大小上限（MB），与队列链路 download_max_mb 对齐
    upload_max_mb: int


@dataclass
class WorkerConfig:
    name: str
    environment: str
    redis: RedisConfig
    queue: QueueConfig
    office: OfficeConfig
    transcode: TranscodeConfig
    http: HttpConfig
    # 转码工作目录（中间产物），用完可清理
    work_dir: str
    # 日志级别
    log_level: str


def load_config(path: str | None = None) -> WorkerConfig:
    config_path = path or os.environ.get("CONFIG_PATH", "config.yaml")
    if not os.path.exists(config_path):
        raise ConfigError(
            f"配置文件不存在：{config_path}（worker 不设代码默认值，"
            "需提供完整 config.yaml，可用 CONFIG_PATH 指定路径）"
        )

    def require(section: dict, key: str, path: str) -> Any:
        """取必填配置键，缺失即报错并指名道姓。"""
        value = section.get(key)
        if value is None:
            raise ConfigError(
                f"{config_path} 缺少配置 {path}（约定所有配置显式写在配置文件，不设代码默认值）"
            )
        return value

    with open(config_path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}

    redis_raw = raw.get("redis") or {}
    queue_raw = raw.get("queue") or {}
    office_raw = raw.get("office") or {}
    transcode_raw = raw.get("transcode") or {}
    http_raw = raw.get("http") or {}

    def office_task_timeout() -> int:
        """office.task_timeout_secs 必填；旧配置键 transcode.soffice_timeout_secs 仍兼容。"""
        value = office_raw.get("task_timeout_secs") or transcode_raw.get("soffice_timeout_secs")
        if value is None:
            value = require(office_raw, "task_timeout_secs", "office.task_timeout_secs")
        return max(1, int(value))

    return WorkerConfig(
        name=str(require(raw, "name", "name")),
        environment=str(require(raw, "environment", "environment")),
        redis=RedisConfig(
            host=str(require(redis_raw, "host", "redis.host")),
            port=int(require(redis_raw, "port", "redis.port")),
            db=int(require(redis_raw, "db", "redis.db")),
            password=str(require(redis_raw, "password", "redis.password")),
        ),
        queue=QueueConfig(
            transcode_queue=str(require(queue_raw, "transcode_queue", "queue.transcode_queue")),
            dead_queue=str(require(queue_raw, "dead_queue", "queue.dead_queue")),
            concurrency=int(require(queue_raw, "concurrency", "queue.concurrency")),
            poll_timeout=int(require(queue_raw, "poll_timeout", "queue.poll_timeout")),
        ),
        office=OfficeConfig(
            executable=str(require(office_raw, "executable", "office.executable")),
            pool_size=max(1, int(require(office_raw, "pool_size", "office.pool_size"))),
            queue_timeout_secs=max(
                1,
                int(require(office_raw, "queue_timeout_secs", "office.queue_timeout_secs")),
            ),
            startup_timeout_secs=max(
                1,
                int(require(office_raw, "startup_timeout_secs", "office.startup_timeout_secs")),
            ),
            task_timeout_secs=office_task_timeout(),
            shutdown_grace_secs=max(
                0,
                int(require(office_raw, "shutdown_grace_secs", "office.shutdown_grace_secs")),
            ),
            validate_on_start=bool(
                require(office_raw, "validate_on_start", "office.validate_on_start")
            ),
        ),
        transcode=TranscodeConfig(
            output_dir=str(require(transcode_raw, "output_dir", "transcode.output_dir")),
            download_max_mb=int(
                require(transcode_raw, "download_max_mb", "transcode.download_max_mb")
            ),
            download_timeout_secs=int(
                require(transcode_raw, "download_timeout_secs", "transcode.download_timeout_secs")
            ),
            status_key_prefix=str(
                require(transcode_raw, "status_key_prefix", "transcode.status_key_prefix")
            ),
            status_ttl_secs=int(
                require(transcode_raw, "status_ttl_secs", "transcode.status_ttl_secs")
            ),
        ),
        http=HttpConfig(
            host=str(require(http_raw, "host", "http.host")),
            port=int(require(http_raw, "port", "http.port")),
            enabled=bool(require(http_raw, "enabled", "http.enabled")),
            upload_max_mb=int(require(http_raw, "upload_max_mb", "http.upload_max_mb")),
        ),
        work_dir=str(require(raw, "work_dir", "work_dir")),
        log_level=str(require(raw, "log_level", "log_level")).upper(),
    )
