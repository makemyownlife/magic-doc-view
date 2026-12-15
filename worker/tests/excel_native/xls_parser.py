"""老 .xls（BIFF8/OLE2 二进制）解析：基于 xlrd（纯 Python），产出与 xlsx 同一模型。

.xls 不是 zip，是 OLE2 复合文档里的 BIFF 二进制记录流，手写解析不现实，
这里用 xlrd 打底（formatting_info=True 才能拿到样式/合并/列宽）。
"""
from __future__ import annotations

import xlrd

from .formatting import format_value
from .model import Cell, CellStyle, Sheet, Workbook

# xlrd 边框线型编号 → CSS 宽度/线型（0 无边框；7 hair 归 1px；各 dash 变体归 dashed）
_BORDER_CSS = {
    0: None, 1: '1px solid', 2: '2px solid', 3: '1px dashed', 4: '1px dotted',
    5: '3px solid', 6: '3px double', 7: '1px solid', 8: '2px dashed',
    9: '1px dashed', 10: '2px dashed', 11: '1px dashed', 12: '2px dashed',
    13: '2px dashed',
}
_DEFAULT_BORDER_COLOR = '#808080'


def _rgb(color_idx: int, colour_map: dict, default: str = None):
    """xlrd 色板下标 → '#RRGGBB'；系统色（64/65 等）不在色板里，落默认。"""
    rgb = colour_map.get(color_idx) if color_idx else None
    if not rgb:
        return default
    return f'#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}'


def _border_css(line_style: int, color_idx: int, colour_map: dict):
    base = _BORDER_CSS.get(line_style)
    if base is None:
        return None
    return f'{base} {_rgb(color_idx, colour_map, _DEFAULT_BORDER_COLOR)}'


def _cell_text(sh, r: int, c: int, ctype: int, fmt_code, datemode: int):
    """单元格 → (显示文本, 原始值)。"""
    value = sh.cell_value(r, c)
    if ctype == xlrd.XL_CELL_NUMBER:
        return format_value(value, fmt_code=fmt_code), value
    if ctype == xlrd.XL_CELL_DATE:
        raw = xlrd.xldate.xldate_as_datetime(value, datemode)
        return format_value(raw), raw
    if ctype == xlrd.XL_CELL_BOOLEAN:
        raw = bool(value)
        return format_value(raw), raw
    if ctype == xlrd.XL_CELL_ERROR:
        return xlrd.error_text_from_code.get(value, '#VALUE!'), None
    if ctype == xlrd.XL_CELL_TEXT:
        return str(value), str(value)
    return '', None  # BLANK：无值但可能有样式


def parse_xls(path) -> Workbook:
    """老 .xls 文件 → Workbook。"""
    wb = xlrd.open_workbook(str(path), formatting_info=True)
    out = Workbook()
    for sh in wb.sheets():
        sheet = Sheet(name=sh.name)
        used_rows, used_cols = 0, 0
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                ctype = sh.cell_type(r, c)
                if ctype == xlrd.XL_CELL_EMPTY:
                    continue
                # XL_CELL_BLANK（无值但有样式）不跳过：边框/底色仍参与渲染

                xf = wb.xf_list[sh.cell_xf_index(r, c)]
                style = CellStyle()
                font = wb.font_list[xf.font_index]
                style.bold = font.bold == 1 or font.weight >= 700
                style.italic = font.italic == 1
                style.font_color = _rgb(font.colour_index, wb.colour_map)
                if xf.background.fill_pattern == 1:  # solid 填充取前景色
                    style.bg_color = _rgb(xf.background.pattern_colour_index, wb.colour_map)
                bd = xf.border
                style.border_left = _border_css(bd.left_line_style, bd.left_colour_index, wb.colour_map)
                style.border_right = _border_css(bd.right_line_style, bd.right_colour_index, wb.colour_map)
                style.border_top = _border_css(bd.top_line_style, bd.top_colour_index, wb.colour_map)
                style.border_bottom = _border_css(bd.bottom_line_style, bd.bottom_colour_index, wb.colour_map)
                if xf.alignment.hor_align == 1:
                    style.align_h = 'left'
                elif xf.alignment.hor_align == 2:
                    style.align_h = 'center'
                elif xf.alignment.hor_align == 3:
                    style.align_h = 'right'

                fmt_code = None
                fmt = wb.format_map.get(xf.format_key)
                if fmt is not None:
                    fmt_code = fmt.format_str
                text, raw = _cell_text(sh, r, c, ctype, fmt_code, wb.datemode)
                if text or ctype == xlrd.XL_CELL_BLANK:
                    sheet.cells[(r, c)] = Cell(text=text, raw=raw, style=style)
                    used_rows, used_cols = max(used_rows, r + 1), max(used_cols, c + 1)

        # 合并区域：xlrd 半开区间 (rlo, rhi, clo, chi) → 闭区间
        sheet.merges = [(rlo, clo, rhi - 1, chi - 1) for (rlo, rhi, clo, chi) in sh.merged_cells]
        for (r1, c1, r2, c2) in sheet.merges:
            used_rows, used_cols = max(used_rows, r2 + 1), max(used_cols, c2 + 1)
        sheet.nrows, sheet.ncols = used_rows, used_cols

        # 列宽：xlrd 单位 1/256 字符 → 字符；隐藏列不渲染
        for col, ci in (sh.colinfo_map or {}).items():
            if not ci.hidden:
                sheet.col_widths[col] = ci.width / 256
        out.sheets.append(sheet)
    return out
