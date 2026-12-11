"""单个转码任务的应用编排。"""

import logging
import shutil
import time
from pathlib import Path

from config import WorkerConfig
from converter.base import ConversionContext
from converter.factory import ConverterFactory
from domain.errors import (
    ConversionError,
    FormatMismatchError,
    UnsupportedFormatError,
)
from domain.file_type import detect_type, ext_matches
from domain.task import TranscodeTask
from component.download_component import DownloadError, download
from component.status_component import (
    ERROR_FORMAT_UNSUPPORTED,
    ERROR_TRANSCODE_FAILED,
    TaskStatusStore,
)

logger = logging.getLogger(__name__)


class TranscodeTaskService:
    def __init__(
        self,
        config: WorkerConfig,
        converter_factory: ConverterFactory,
        status_store: TaskStatusStore,
    ):
        self._config = config
        self._converter_factory = converter_factory
        self._status_store = status_store

    def process(self, task: TranscodeTask) -> None:
        task_dir = (Path(self._config.work_dir) / task.task_id).resolve()
        task_dir.mkdir(parents=True, exist_ok=True)
        try:
            total_started = time.perf_counter()
            self._status_store.report_transcoding(task.task_id)
            source_path = Path(
                download(
                    task.source_url,
                    str(task_dir),
                    task.file_ext,
                    max_mb=self._config.transcode.download_max_mb,
                    timeout_secs=self._config.transcode.download_timeout_secs,
                )
            )
            download_secs = time.perf_counter() - total_started

            check_started = time.perf_counter()
            detected = detect_type(str(source_path))
            if not ext_matches(task.file_ext, detected):
                raise FormatMismatchError(
                    f"文件魔数({detected})与扩展名({task.file_ext})不符，疑似伪装文件"
                )

            converter = self._converter_factory.get(task.file_ext)
            output_path = converter.convert(
                ConversionContext(
                    task=task,
                    source_path=source_path,
                    task_dir=task_dir,
                    output_dir=Path(self._config.transcode.output_dir).resolve(),
                    # HTML 产物图片走静态文件外链（gateway /api/doc/asset 下发），
                    # 避免 base64 内联把产物撑大；HTTP 直转留空走内联保持单文件自包含
                    asset_base_url="/api/doc/asset",
                )
            )
            convert_secs = time.perf_counter() - check_started
            total_secs = time.perf_counter() - total_started
            logger.info(
                "任务完成: task_id=%s output=%s | 转码性能: 总耗时 %.2fs（下载 %.2fs / 校验+转换 %.2fs）",
                task.task_id, output_path, total_secs, download_secs, convert_secs,
            )
            self._status_store.report_success(
                task.task_id,
                preview_path=task.artifact_name,
            )
        except UnsupportedFormatError as exc:
            self._report_failed(task, ERROR_FORMAT_UNSUPPORTED, exc)
            raise
        except (DownloadError, FormatMismatchError, ConversionError, OSError) as exc:
            self._report_failed(task, ERROR_TRANSCODE_FAILED, exc)
            raise
        except Exception as exc:
            logger.exception("未预期的转码异常: task_id=%s", task.task_id)
            self._report_failed(task, ERROR_TRANSCODE_FAILED, exc)
            raise
        finally:
            shutil.rmtree(task_dir, ignore_errors=True)

    def _report_failed(self, task: TranscodeTask, error_code: int, exc: Exception) -> None:
        self._status_store.report_failed(
            task.task_id,
            error_code=error_code,
            error_msg=str(exc),
        )
