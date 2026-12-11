"""按源文件类型选择转换策略。"""

from converter.base import BaseConverter
from converter.libreoffice_converter import LibreOfficeConverter
from converter.pdf_converter import PdfPassthroughConverter
from domain.errors import UnsupportedFormatError
from component.office_component import OfficeComponent


class ConverterFactory:
    OFFICE_EXTENSIONS = frozenset({"doc", "docx", "xls", "xlsx", "ppt", "pptx", "wps", "et", "dps"})

    def __init__(self, office: OfficeComponent):
        self._pdf = PdfPassthroughConverter()
        self._office = LibreOfficeConverter(office)

    def get(self, file_ext: str) -> BaseConverter:
        normalized = file_ext.lower().lstrip(".")
        if normalized == "pdf":
            return self._pdf
        if normalized in self.OFFICE_EXTENSIONS:
            return self._office
        raise UnsupportedFormatError(f"文档格式不支持：{normalized}")
