"""LibreOffice 转换器。"""

from pathlib import Path

from converter.base import BaseConverter, ConversionContext
from component.office_component import OfficeComponent


class LibreOfficeConverter(BaseConverter):
    def __init__(self, office: OfficeComponent):
        self._office = office

    def convert(self, context: ConversionContext) -> Path:
        return self._office.convert(
            source_path=context.source_path,
            task_dir=context.task_dir,
            output_dir=context.output_dir,
            task_id=context.task.task_id,
            file_ext=context.task.file_ext,
            output_name=context.task.artifact_name,
            target_format=context.task.target_format,
            assets_base_url=context.asset_base_url,
        )
