"""LibreOffice 转换器。"""

from pathlib import Path

from converter.base import BaseConverter, ConversionContext
from infrastructure.office_manager import OfficeManager


class LibreOfficeConverter(BaseConverter):
    def __init__(self, manager: OfficeManager):
        self._manager = manager

    def convert(self, context: ConversionContext) -> Path:
        return self._manager.convert(
            source_path=context.source_path,
            task_dir=context.task_dir,
            output_dir=context.output_dir,
            task_id=context.task.task_id,
            file_ext=context.task.file_ext,
        )
