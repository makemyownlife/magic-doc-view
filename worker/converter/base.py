"""转换器抽象。"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from domain.task import TranscodeTask


@dataclass(frozen=True)
class ConversionContext:
    task: TranscodeTask
    source_path: Path
    task_dir: Path
    output_dir: Path
    # HTML 产物图片的外链基址（如 "/api/doc/asset"）：非空时 sidecar 图片以静态文件
    # 外链（{base}/{sha}/imgN.png）而非 base64 内联；留空则内联为 data URI（HTTP 直转
    # 的单文件下载场景必须自包含）
    asset_base_url: str = ""


class BaseConverter(ABC):
    @abstractmethod
    def convert(self, context: ConversionContext) -> Path:
        """转换并返回最终 PDF 路径。"""
