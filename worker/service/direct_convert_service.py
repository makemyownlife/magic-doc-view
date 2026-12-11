"""HTTP 直转编排：本地上传文件 → 校验 → 转 PDF/HTML → 返回产物路径。

与 ``TranscodeTaskService``（队列链路）共用 ``ConverterFactory`` 和 OfficeComponent，
区别是不经下载、不回写 Redis 状态；产物写到独立目录，由 HTTP 层读完后清理。
"""

import logging
import shutil
import time
import uuid
from pathlib import Path

from config import WorkerConfig
from converter.base import ConversionContext
from converter.factory import ConverterFactory
from domain.errors import ConversionError, FormatMismatchError, UnsupportedFormatError
from domain.file_type import detect_type, ext_matches
from domain.task import SUPPORTED_EXTENSIONS, TranscodeTask

logger = logging.getLogger(__name__)

# HTTP 直转只服务可转码格式：ofd 是直通格式（前端渲染，不产 PDF/HTML），不在此列
CONVERTIBLE_EXTENSIONS = SUPPORTED_EXTENSIONS - {"ofd"}


class DirectConvertService:
    def __init__(self, config: WorkerConfig, converter_factory: ConverterFactory):
        self._config = config
        self._converter_factory = converter_factory
        self._output_dir = (Path(config.work_dir) / "http").resolve()
        self._output_dir.mkdir(parents=True, exist_ok=True)

    @property
    def max_upload_bytes(self) -> int:
        return self._config.http.upload_max_mb * 1024 * 1024

    def convert(self, filename: str, content: bytes) -> tuple[Path, str]:
        """把上传的文件转为 PDF/HTML（xls/xlsx → HTML，其余 → PDF）。

        返回 ``(output_path, download_name)``；调用方负责在响应发完后删除 output_path。
        """
        file_ext = filename.rsplit(".", 1)[-1].lower().lstrip(".") if "." in filename else ""
        if file_ext not in CONVERTIBLE_EXTENSIONS:
            raise UnsupportedFormatError(f"文档格式不支持：{file_ext or '<empty>'}")

        task_id = uuid.uuid4().hex
        task_dir = (Path(self._config.work_dir) / "http" / task_id).resolve()
        task_dir.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        try:
            source_path = task_dir / f"{task_id}.{file_ext}"
            source_path.write_bytes(content)

            detected = detect_type(str(source_path))
            if not ext_matches(file_ext, detected):
                raise FormatMismatchError(
                    f"文件魔数({detected})与扩展名({file_ext})不符，疑似伪装文件"
                )

            task = TranscodeTask(
                task_id=task_id,
                source_url="",
                file_name=filename,
                file_ext=file_ext,
            )
            check_started = time.perf_counter()
            converter = self._converter_factory.get(file_ext)
            output_path = converter.convert(
                ConversionContext(
                    task=task,
                    source_path=source_path,
                    task_dir=task_dir,
                    output_dir=self._output_dir,
                )
            )
            logger.info(
                "HTTP 直转完成: task_id=%s file=%s (%d bytes) | 直转性能: 总耗时 %.2fs（转换 %.2fs）",
                task_id, filename, len(content),
                time.perf_counter() - started, time.perf_counter() - check_started,
            )
            download_name = f"{filename[: -len(file_ext) - 1] or task_id}{output_path.suffix}"
            return output_path, download_name
        finally:
            shutil.rmtree(task_dir, ignore_errors=True)

    def cleanup(self, pdf_path: Path) -> None:
        pdf_path.unlink(missing_ok=True)
