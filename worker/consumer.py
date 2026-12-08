"""转码任务队列消费循环。

流程：gateway 把转码任务 JSON RPUSH 到 transcode_queue，
worker 循环 BLPOP 取出任务，放入线程池并发处理；
处理失败的任务落入 dead_queue，便于排查与重试。
"""

import json
import logging
import os
import shutil
import signal
import threading
from concurrent.futures import ThreadPoolExecutor

import redis

import status as status_mod
import transcoder
from config import QueueConfig, WorkerConfig
from downloader import DownloadError, download
from filetype import detect_type, ext_matches
from transcoder import FormatMismatchError, UnsupportedFormatError

logger = logging.getLogger(__name__)

_shutdown = threading.Event()


def _handle_signal(signum, _frame):
    logger.info("收到信号 %s，准备退出...", signum)
    _shutdown.set()


def process_task(client: redis.Redis, config: WorkerConfig, payload: dict) -> None:
    """处理单个转码任务。

    流程：写 transcoding 状态 → 下载（限时限量）→ 魔数检测与扩展名交叉校验
    → 路由（pdf 直通 / soffice 转码 / 不支持即失败）→ 产物落共享目录
    → 写终态。任何异常写 failed 状态后 re-raise（由 _run_task 落死信队列）。

    重试语义：只落死信队列，不自动重试（URL 拉取类失败多为确定性失败）；
    payload 幂等（task_id 不变，重放覆盖产物），人工 RPUSH 原始 body 即可重跑。
    """
    task_id = payload.get("task_id")
    source_url = payload.get("source_url")
    file_ext = (payload.get("file_ext") or "").lower()
    if not task_id or not source_url or not file_ext:
        raise ValueError(f"任务参数不合法: 缺少 task_id/source_url/file_ext，payload={payload}")

    tc = config.transcode
    task_dir = os.path.join(config.work_dir, task_id)
    os.makedirs(task_dir, exist_ok=True)
    try:
        status_mod.report(client, config, task_id, "transcoding")

        src = download(
            source_url,
            task_dir,
            file_ext,
            max_mb=tc.download_max_mb,
            timeout_secs=tc.download_timeout_secs,
        )

        detected = detect_type(src)
        if not ext_matches(file_ext, detected):
            raise FormatMismatchError(
                f"文件魔数({detected})与扩展名({file_ext})不符，疑似伪装文件"
            )

        action = transcoder.route(file_ext, detected)
        if action == "passthrough":
            # PDF 直通：产物按 task_id 命名落共享目录
            output_path = os.path.join(tc.output_dir, f"{task_id}.pdf")
            shutil.copyfile(src, output_path)
            logger.info("PDF 直通: %s", output_path)
        elif action == "soffice":
            output_path = transcoder.convert_to_pdf(
                src, task_dir, tc.output_dir, task_id, file_ext, tc.soffice_timeout_secs
            )
        else:
            raise UnsupportedFormatError(f"文档格式不支持：{file_ext}")

        status_mod.report(
            client, config, task_id, "success", preview_path=f"{task_id}.pdf"
        )
    except UnsupportedFormatError as e:
        status_mod.report(
            client, config, task_id, "failed",
            error_code=status_mod.ERROR_FORMAT_UNSUPPORTED, error_msg=str(e),
        )
        raise
    except (DownloadError, FormatMismatchError, transcoder.TranscodeError, ValueError) as e:
        status_mod.report(
            client, config, task_id, "failed",
            error_code=status_mod.ERROR_TRANSCODE_FAILED, error_msg=str(e),
        )
        raise
    except Exception as e:
        # 未预期异常也要写终态，避免 gateway 永远停在 transcoding
        logger.exception("任务处理出现未预期异常")
        status_mod.report(
            client, config, task_id, "failed",
            error_code=status_mod.ERROR_TRANSCODE_FAILED, error_msg=str(e),
        )
        raise
    finally:
        shutil.rmtree(task_dir, ignore_errors=True)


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
            futures.append(pool.submit(_run_task, client, config, body))

        logger.info("等待在途任务完成（%d 个）...", len(futures))
        for f in futures:
            f.result()


def _run_task(client: redis.Redis, config: WorkerConfig, body: bytes) -> None:
    try:
        payload = json.loads(body)
        process_task(client, config, payload)
    except Exception:
        logger.exception("任务处理失败，落入死信队列 %s", config.queue.dead_queue)
        try:
            client.rpush(config.queue.dead_queue, body)
        except redis.RedisError:
            logger.exception("死信队列写入失败")
