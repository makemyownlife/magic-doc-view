"""转码任务状态存储接口与 Redis 实现。"""

import json
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone

import redis

from config import WorkerConfig

logger = logging.getLogger(__name__)

ERROR_FORMAT_UNSUPPORTED = 1_000_700_002
ERROR_TRANSCODE_FAILED = 1_000_700_003


def now_cn() -> str:
    """返回与 Gateway 一致的北京时间挂钟字符串。"""
    tz = timezone(timedelta(hours=8))
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


class TaskStatusStore(ABC):
    """任务服务使用的状态存储端口。"""

    @abstractmethod
    def report_transcoding(self, task_id: str) -> None:
        """记录任务开始转码。"""

    @abstractmethod
    def report_success(self, task_id: str, preview_path: str) -> None:
        """记录任务成功。"""

    @abstractmethod
    def report_failed(self, task_id: str, error_code: int, error_msg: str) -> None:
        """记录任务失败。"""


class RedisTaskStatusStore(TaskStatusStore):
    """使用 Redis SETEX 保存 Gateway 状态契约。"""

    def __init__(self, client: redis.Redis, config: WorkerConfig):
        self._client = client
        self._key_prefix = config.transcode.status_key_prefix
        self._ttl_secs = config.transcode.status_ttl_secs

    def report_transcoding(self, task_id: str) -> None:
        self._report(task_id, "transcoding")

    def report_success(self, task_id: str, preview_path: str) -> None:
        self._report(task_id, "success", preview_path=preview_path)

    def report_failed(self, task_id: str, error_code: int, error_msg: str) -> None:
        self._report(
            task_id,
            "failed",
            error_code=error_code,
            error_msg=error_msg,
        )

    def status_key(self, task_id: str) -> str:
        return f"{self._key_prefix}{task_id}"

    def _report(
        self,
        task_id: str,
        status: str,
        *,
        preview_path: str = "",
        error_code: int = 0,
        error_msg: str = "",
    ) -> None:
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
        self._client.setex(self.status_key(task_id), self._ttl_secs, payload)
        logger.info("状态回写: task_id=%s status=%s", task_id, status)
