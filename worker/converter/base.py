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


class BaseConverter(ABC):
    @abstractmethod
    def convert(self, context: ConversionContext) -> Path:
        """转换并返回最终 PDF 路径。"""
