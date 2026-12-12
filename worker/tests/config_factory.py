"""测试专用配置工厂。

生产约定：配置全部显式写在 config.yaml，数据类不设默认值。
测试需要一个完整配置对象才能构造组件，这里集中给出显式基线值，
用例只覆盖自己关心的字段。
"""

from config import (
    HttpConfig,
    OfficeConfig,
    QueueConfig,
    RedisConfig,
    TranscodeConfig,
    WorkerConfig,
)


def build_office_config(**overrides) -> OfficeConfig:
    values = dict(
        executable="soffice",
        pool_size=2,
        queue_timeout_secs=60,
        startup_timeout_secs=15,
        task_timeout_secs=300,
        shutdown_grace_secs=5,
        validate_on_start=True,
    )
    values.update(overrides)
    return OfficeConfig(**values)


def build_transcode_config(**overrides) -> TranscodeConfig:
    values = dict(
        output_dir="./data/preview",
        download_max_mb=50,
        download_timeout_secs=60,
        status_key_prefix="docview:task:",
        status_ttl_secs=604800,
    )
    values.update(overrides)
    return TranscodeConfig(**values)


def build_config(**overrides) -> WorkerConfig:
    values = dict(
        name="doc-view-worker-test",
        environment="test",
        redis=RedisConfig(host="127.0.0.1", port=6379, db=10, password=""),
        queue=QueueConfig(
            transcode_queue="docview:transcode:queue",
            dead_queue="docview:transcode:dead",
            concurrency=2,
            poll_timeout=5,
        ),
        office=build_office_config(),
        transcode=build_transcode_config(),
        http=HttpConfig(host="0.0.0.0", port=8095, enabled=True, upload_max_mb=50),
        work_dir="./tmp",
        log_level="INFO",
    )
    values.update(overrides)
    return WorkerConfig(**values)
