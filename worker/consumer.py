"""转码任务队列消费循环骨架。

流程：gateway 把转码任务 JSON RPUSH 到 transcode_queue，
worker 循环 BLPOP 取出任务，放入线程池并发处理；
处理失败的任务落入 dead_queue，便于排查与重试。
"""

import json
import logging
import signal
import threading
from concurrent.futures import ThreadPoolExecutor

import redis

from config import QueueConfig, WorkerConfig

logger = logging.getLogger(__name__)

_shutdown = threading.Event()


def _handle_signal(signum, _frame):
    logger.info("收到信号 %s，准备退出...", signum)
    _shutdown.set()


def process_task(payload: dict) -> None:
    """处理单个转码任务。

    TODO: 补充真实转码逻辑（ LibreOffice / PDF 渲染等）：
      1. 按 payload 中的文件Key拉取源文件
      2. 调用转码工具转换为预览格式
      3. 产物回写存储，任务状态回写数据库/Redis
    """
    logger.info("处理转码任务: %s", payload)
    raise NotImplementedError("转码逻辑待实现")


def run_consumer(config: WorkerConfig, client: redis.Redis) -> None:
    queue: QueueConfig = config.queue

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    logger.info(
        "消费循环启动: queue=%s concurrency=%d",
        queue.transcode_queue,
        queue.concurrency,
    )

    with ThreadPoolExecutor(max_workers=queue.concurrency) as pool:
        futures = []
        while not _shutdown.is_set():
            try:
                raw = client.blpop(queue.transcode_queue, timeout=queue.poll_timeout)
            except redis.RedisError as e:
                logger.error("Redis 异常，%ds 后重试: %s", queue.poll_timeout, e)
                _shutdown.wait(queue.poll_timeout)
                continue

            if raw is None:
                continue

            _queue_name, body = raw
            futures.append(pool.submit(_run_task, client, queue, body))

        logger.info("等待在途任务完成（%d 个）...", len(futures))
        for f in futures:
            f.result()


def _run_task(client: redis.Redis, queue: QueueConfig, body: bytes) -> None:
    try:
        payload = json.loads(body)
        process_task(payload)
    except Exception:
        logger.exception("任务处理失败，落入死信队列 %s", queue.dead_queue)
        try:
            client.rpush(queue.dead_queue, body)
        except redis.RedisError:
            logger.exception("死信队列写入失败")
