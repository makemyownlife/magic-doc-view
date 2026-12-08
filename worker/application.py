"""Worker 组件装配与生命周期管理。"""

from __future__ import annotations

import logging
import os
import signal
import threading

from config import WorkerConfig
from converter.factory import ConverterFactory
from infrastructure.office_component import LibreOfficeComponent
from infrastructure.redis_component import RedisComponent
from infrastructure.status_component import RedisTaskStatusStore
from job.transcode_consumer import TranscodeConsumer
from service.task_service import TranscodeTaskService

logger = logging.getLogger(__name__)


class WorkerApplication:
    def __init__(self, config: WorkerConfig):
        self._config = config
        self._redis = RedisComponent(config.redis)
        self._office = LibreOfficeComponent(config.office)
        self._consumer: TranscodeConsumer | None = None
        self._stopping = threading.Event()

    def run(self) -> None:
        self._install_signal_handlers()
        os.makedirs(self._config.work_dir, exist_ok=True)
        os.makedirs(self._config.transcode.output_dir, exist_ok=True)

        try:
            client = self._redis.start()
            self._office.start()
            task_service = TranscodeTaskService(
                self._config,
                ConverterFactory(self._office),
                RedisTaskStatusStore(client, self._config),
            )
            self._consumer = TranscodeConsumer(client, self._config.queue, task_service)
            self._consumer.start()
            logger.info(
                "Worker 启动完成: name=%s environment=%s",
                self._config.name,
                self._config.environment,
            )
            self._consumer.wait()
        finally:
            self.stop()

    def stop(self) -> None:
        if self._stopping.is_set():
            return
        self._stopping.set()
        logger.info("Worker 开始关闭")
        if self._consumer is not None:
            self._consumer.stop()
        self._office.stop()
        self._redis.stop()
        logger.info("Worker 已关闭")

    def _install_signal_handlers(self) -> None:
        def handle_signal(signum, _frame):
            logger.info("收到信号 %s", signum)
            self.stop()

        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)
