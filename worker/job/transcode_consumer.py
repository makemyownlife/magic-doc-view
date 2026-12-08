"""Redis 转码队列消费者。

每个工作线程只在空闲时执行 BLPOP，因此不会把大量任务提前搬到进程内存；
也不再保留无限增长的 Future 列表。
"""

from __future__ import annotations

import json
import logging
import threading

import redis

from config import QueueConfig
from domain.task import TranscodeTask
from service.task_service import TranscodeTaskService

logger = logging.getLogger(__name__)


class TranscodeConsumer:
    def __init__(
        self,
        client: redis.Redis,
        config: QueueConfig,
        task_service: TranscodeTaskService,
    ):
        self._client = client
        self._config = config
        self._task_service = task_service
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        logger.info(
            "启动转码消费者: queue=%s workers=%d",
            self._config.transcode_queue,
            self._config.concurrency,
        )
        for worker_id in range(self._config.concurrency):
            thread = threading.Thread(
                target=self._worker_loop,
                args=(worker_id,),
                name=f"transcode-{worker_id}",
                daemon=False,
            )
            thread.start()
            self._threads.append(thread)

    def wait(self) -> None:
        for thread in self._threads:
            thread.join()

    def stop(self) -> None:
        self._stop_event.set()
        for thread in self._threads:
            # 不再领取新任务，但等待在途下载/转码结束。Office 自身有任务超时，
            # 容器 stop_grace_period 需要覆盖该时间。
            thread.join()
        logger.info("转码消费者已停止")

    def _worker_loop(self, worker_id: int) -> None:
        while not self._stop_event.is_set():
            try:
                raw = self._client.blpop(
                    self._config.transcode_queue,
                    timeout=self._config.poll_timeout,
                )
                if raw is None:
                    continue
                _queue_name, body = raw
                self._handle_message(worker_id, body)
            except redis.RedisError as exc:
                logger.error("worker=%d Redis 异常: %s", worker_id, exc)
                self._stop_event.wait(self._config.poll_timeout)
            except Exception:
                logger.exception("worker=%d 消费循环异常", worker_id)

    def _handle_message(self, worker_id: int, body: bytes | str) -> None:
        try:
            payload = json.loads(body)
            task = TranscodeTask.from_payload(payload)
            logger.info("worker=%d 开始任务: task_id=%s", worker_id, task.task_id)
            self._task_service.process(task)
        except Exception:
            logger.exception("worker=%d 任务失败，写入死信队列", worker_id)
            try:
                self._client.rpush(self._config.dead_queue, body)
            except redis.RedisError:
                logger.exception("死信队列写入失败")
