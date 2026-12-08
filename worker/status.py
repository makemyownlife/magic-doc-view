"""任务状态回写：worker SETEX 写 Redis，gateway 查询时读（惰性回写 DB）。

状态 JSON 契约（与 gateway/doc_task_service.rs 的 WorkerStatus 结构对齐，双方
唯一事实源）：
    {"task_id": "...", "status": "transcoding|success|failed",
     "preview_path": "...", "error_code": 0, "error_msg": "", "finished_at": "..."}
"""

import json
import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

# 错误码与 gateway doc_view 段对齐（domain/result_enum.rs）
ERROR_FORMAT_UNSUPPORTED = 1_000_700_002
ERROR_TRANSCODE_FAILED = 1_000_700_003


def now_cn() -> str:
    """北京时间挂钟，与 gateway now_cn() 同口径。"""
    tz = timezone(timedelta(hours=8))
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def status_key(config, task_id: str) -> str:
    return f"{config.transcode.status_key_prefix}{task_id}"


def report(
    client,
    config,
    task_id: str,
    status: str,
    *,
    preview_path: str = "",
    error_code: int = 0,
    error_msg: str = "",
) -> None:
    """回写任务状态（SETEX，TTL 7 天）。

    Redis 异常时抛出让任务进死信队列——状态丢失会让 gateway 永远停在
    pending，宁可留线索排查。
    """
    payload = json.dumps(
        {
            "task_id": task_id,
            "status": status,
            "preview_path": preview_path,
            "error_code": error_code,
            "error_msg": error_msg,
            "finished_at": now_cn(),
        },
        ensure_ascii=False,
    )
    client.setex(status_key(config, task_id), config.transcode.status_ttl_secs, payload)
    logger.info("状态回写: task_id=%s status=%s", task_id, status)
