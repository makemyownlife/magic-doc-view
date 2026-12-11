"""按源文件类型选择转换策略。"""

from converter.base import BaseConverter
from converter.libreoffice_converter import LibreOfficeConverter
from converter.pdf_converter import PassthroughConverter
from domain.errors import UnsupportedFormatError
from component.office_component import OfficeComponent


class ConverterFactory:
    OFFICE_EXTENSIONS = frozenset({"doc", "docx", "xls", "xlsx", "ppt", "pptx", "wps", "et", "dps"})
    # 直通扩展名：pdf 正常预览、ofd 前端 ofd.js/cnofd 渲染（与 gateway is_passthrough_ext 对齐）
    PASSTHROUGH_EXTENSIONS = frozenset({"pdf", "ofd"})

    def __init__(self, office: OfficeComponent):
        self._passthrough = PassthroughConverter()
        self._office = LibreOfficeConverter(office)

    def get(self, file_ext: str) -> BaseConverter:
        normalized = file_ext.lower().lstrip(".")
        if normalized in self.PASSTHROUGH_EXTENSIONS:
            return self._passthrough
        if normalized in self.OFFICE_EXTENSIONS:
            return self._office
        raise UnsupportedFormatError(f"文档格式不支持：{normalized}")
