"""转码任务消息模型与输入边界校验。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from domain.errors import TaskValidationError

TASK_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
URL_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
SUPPORTED_EXTENSIONS = frozenset({"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "wps", "et", "dps", "ofd"})
# 转 HTML 的扩展名：Excel 转 PDF 受打印分页影响版式易乱，转 HTML 保合并/颜色/边框/列宽
HTML_TARGET_EXTENSIONS = frozenset({"xls", "xlsx", "et"})


@dataclass(frozen=True)
class TranscodeTask:
    task_id: str
    source_url: str
    file_name: str
    file_ext: str
    created_at: str = ""
    # 源文件 URL 的 SHA-256（gateway 建任务时计算写入；缺省为空，兼容旧 gateway）
    url_sha256: str = ""

    @property
    def target_format(self) -> str:
        """最终产物格式：xls/xlsx/et 转 HTML，ofd 原样直通（.ofd），其余 Office 转 PDF"""
        if self.file_ext in HTML_TARGET_EXTENSIONS:
            return "html"
        return "ofd" if self.file_ext == "ofd" else "pdf"

    @property
    def artifact_name(self) -> str:
        """最终产物文件名：有 URL hash 时按 hash 命名（同 URL 跨任务复用同一份），否则按 task_id"""
        return f"{self.url_sha256 or self.task_id}.{self.target_format}"

    @classmethod
    def from_payload(cls, payload: dict) -> "TranscodeTask":
        if not isinstance(payload, dict):
            raise TaskValidationError("任务必须是 JSON object")

        task_id = str(payload.get("task_id") or "").strip().lower()
        source_url = str(payload.get("source_url") or "").strip()
        file_name = str(payload.get("file_name") or "").strip()
        file_ext = str(payload.get("file_ext") or "").strip().lower().lstrip(".")
        url_sha256 = str(payload.get("url_sha256") or "").strip().lower()

        if not TASK_ID_PATTERN.fullmatch(task_id):
            raise TaskValidationError("task_id 必须是 32 位小写 UUID hex")
        if not source_url:
            raise TaskValidationError("缺少 source_url")
        if file_ext not in SUPPORTED_EXTENSIONS:
            raise TaskValidationError(f"file_ext 不受支持: {file_ext or '<empty>'}")
        if url_sha256 and not URL_SHA256_PATTERN.fullmatch(url_sha256):
            raise TaskValidationError("url_sha256 必须是 64 位小写 hex（可为空，兼容旧 gateway）")
        if not file_name:
            file_name = f"{task_id}.{file_ext}"

        return cls(
            task_id=task_id,
            source_url=source_url,
            file_name=file_name,
            file_ext=file_ext,
            created_at=str(payload.get("created_at") or ""),
            url_sha256=url_sha256,
        )
