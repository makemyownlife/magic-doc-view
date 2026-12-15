"""Workbook 模型 → 单文件 HTML（内联样式，无外部资源）。

结构：每个工作表一个 section（表名 + table）；合并区域转 rowspan/colspan，
被覆盖格不输出；列宽经 Excel 字符宽近似换算（width*7+5 px）写入 colgroup；
单元格样式转内联 style，未设置样式的格靠页内默认 CSS 呈现网格线。
"""
from __future__ import annotations

from .model import CellStyle, Sheet, Workbook

_ESC = str.maketrans({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})

_PAGE_TMPL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>Excel 预览</title>
<style>
body {{ margin: 0; padding: 16px; background: #f5f6f7; color: #333;
       font: 13px/1.5 -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; }}
.xl-sheet {{ margin-bottom: 24px; }}
.xl-sheet-name {{ margin: 0 0 8px; font-size: 14px; font-weight: 600; color: #555; }}
table {{ border-collapse: collapse; background: #fff; table-layout: fixed; }}
td {{ min-width: 24px; height: 22px; padding: 0 4px; border: 1px solid #e0e0e0;
     vertical-align: middle; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
</style>
</head>
<body>
{body}
</body>
</html>
"""


def _esc(text: str) -> str:
    return text.translate(_ESC)


def _cell_css(style: CellStyle) -> str:
    parts = []
    if style.bg_color:
        parts.append(f'background-color:{style.bg_color}')
    if style.font_color:
        parts.append(f'color:{style.font_color}')
    if style.bold:
        parts.append('font-weight:700')
    if style.italic:
        parts.append('font-style:italic')
    if style.align_h:
        parts.append(f'text-align:{style.align_h}')
    if style.align_v:
        # Excel 竖直对齐的 center 对应 CSS 的 middle
        parts.append(f'vertical-align:{"middle" if style.align_v == "center" else style.align_v}')
    if style.wrap:
        parts.append('white-space:pre-wrap')
    for side in ('top', 'bottom', 'left', 'right'):
        border = getattr(style, f'border_{side}')
        if border:
            parts.append(f'border-{side}:{border}')
    return ';'.join(parts)


def _render_table(sheet: Sheet) -> str:
    covered = set()
    span_of = {}  # 合并主格 → (rowspan, colspan)
    for (r1, c1, r2, c2) in sheet.merges:
        span_of[(r1, c1)] = (r2 - r1 + 1, c2 - c1 + 1)
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                if (r, c) != (r1, c1):
                    covered.add((r, c))

    colgroup = []
    for c in range(sheet.ncols):
        width = sheet.col_widths.get(c)
        if width:
            colgroup.append(f'<col style="width:{max(1, int(width * 7 + 5))}px">')
        else:
            colgroup.append('<col>')

    rows = []
    for r in range(sheet.nrows):
        tds = []
        for c in range(sheet.ncols):
            if (r, c) in covered:
                continue
            cell = sheet.cells.get((r, c))
            attrs = ''
            css = _cell_css(cell.style) if cell else ''
            if css:
                attrs += f' style="{_esc(css)}"'
            if (r, c) in span_of:
                rowspan, colspan = span_of[(r, c)]
                if rowspan > 1:
                    attrs += f' rowspan="{rowspan}"'
                if colspan > 1:
                    attrs += f' colspan="{colspan}"'
            text = cell.text if cell else ''
            tds.append(f'<td{attrs}>{_esc(text)}</td>')
        rows.append(f'<tr>{"".join(tds)}</tr>')

    return ('<table>' + '<colgroup>' + ''.join(colgroup) + '</colgroup>'
            + ''.join(rows) + '</table>')


def render_workbook(wb: Workbook) -> str:
    sections = []
    for sheet in wb.sheets:
        sections.append(
            f'<section class="xl-sheet"><h2 class="xl-sheet-name">{_esc(sheet.name)}</h2>'
            f'{_render_table(sheet)}</section>')
    return _PAGE_TMPL.format(body=''.join(sections))
