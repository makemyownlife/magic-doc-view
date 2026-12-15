"""原生 Excel → HTML 转换实验（不经 LibreOffice）。

xlsx（Office Open XML，zip 包）走标准库 zipfile + ElementTree 手写解析；
老 .xls（BIFF8/OLE2 二进制）走 xlrd（纯 Python）。
两条路产出同一 Workbook 模型（model.py），再渲染为单文件 HTML（html_renderer.py）。

实验代码，整体放在 tests/ 下统一分析验证；未接入转码链路。
跑通并评估效果后，再决定是否升级为 converter/ 的正式路线、替换
`soffice --convert-to html`。
"""
from pathlib import Path

from .html_renderer import render_workbook
from .model import Cell, CellStyle, Sheet, Workbook

__all__ = ['excel_to_html', 'parse_workbook', 'render_workbook',
           'Cell', 'CellStyle', 'Sheet', 'Workbook']


def parse_workbook(path) -> Workbook:
    """按扩展名分派解析器，产出 Workbook 模型。"""
    suffix = Path(path).suffix.lower()
    if suffix == '.xlsx':
        from .xlsx_parser import parse_xlsx
        return parse_xlsx(path)
    if suffix == '.xls':
        from .xls_parser import parse_xls
        return parse_xls(path)
    raise ValueError(f'excel_native 暂只支持 .xls/.xlsx，收到 {suffix!r}')


def excel_to_html(path) -> str:
    """Excel 文件 → 单文件 HTML（内联样式，无外部资源）。"""
    return render_workbook(parse_workbook(path))
