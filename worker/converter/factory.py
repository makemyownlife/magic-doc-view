"""按源文件类型选择转换策略。"""

from converter.base import BaseConverter
from converter.libreoffice_converter import LibreOfficeConverter
from converter.pdf_converter import PassthroughConverter
from domain.errors import UnsupportedFormatError
from component.office_component import OfficeComponent


class ConverterFactory:
    OFFICE_EXTENSIONS = frozenset({"doc", "docx", "xls", "xlsx", "ppt", "pptx", "wps", "et", "dps"})
    # 直通落盘扩展名：pdf 正常预览、ofd 前端 cnofd 渲染。注意与 gateway is_passthrough_ext
    # 刻意不对称——gateway 侧直通扩展名还含 xlsx（前端 Luckysheet 渲染原文件，任务根本
    # 不会进队列），但 pdf_passthrough=off 时 xlsx 仍会入队走 LibreOffice → HTML 转码，
    # 此处不能加 xlsx，否则 off 模式下 xlsx 会错误地走落盘直通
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
