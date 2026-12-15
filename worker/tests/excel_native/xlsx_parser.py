"""xlsx（Office Open XML）原生解析：标准库 zipfile + ElementTree，零第三方依赖。

xlsx 本质是 zip 包：xl/workbook.xml（工作表清单）、xl/_rels/workbook.xml.rels
（rId → 文件路径）、xl/sharedStrings.xml（共享字符串池）、xl/styles.xml（样式表）、
xl/worksheets/sheetN.xml（单元格数据）。本模块只读取预览需要的部分，
大表用 iterparse 边读边清，内存不随行数线性膨胀。
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from typing import Dict, List, Optional, Tuple

from .formatting import format_value, is_date_fmt, serial_to_datetime
from .model import Cell, CellStyle, Sheet, Workbook

NS_MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
NS_OFF_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
NS_PKG_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'

_REF_RE = re.compile(r'([A-Z]+)(\d+)')

# 边框线型名 → CSS 宽度/线型（未列出的按 1px solid 处理）
_BORDER_CSS = {
    'thin': '1px solid', 'medium': '2px solid', 'thick': '3px solid', 'hair': '1px solid',
    'dotted': '1px dotted', 'double': '3px double',
    'dashed': '1px dashed', 'dashDot': '1px dashed', 'slantDashDot': '1px dashed',
    'mediumDashed': '2px dashed', 'mediumDashDot': '2px dashed',
    'mediumDashDotDot': '2px dashed',
}
_DEFAULT_BORDER_COLOR = '#808080'

# 列定义里的超大 repeated 区间截断上限（防止尾部 min=1 max=16384 之类的空列刷字典）
_COL_RANGE_CAP = 1024


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _ref_to_rc(ref: str) -> Tuple[int, int]:
    """单元格引用 'BC12' → (0基行, 0基列)。"""
    m = _REF_RE.fullmatch(ref)
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)) - 1, col - 1


def _merge_to_rcs(ref: str) -> Tuple[int, int, int, int]:
    """合并引用 'A1:C1' → (r1, c1, r2, c2) 闭区间。"""
    (r1, c1), (r2, c2) = _ref_to_rc(ref.split(':')[0]), _ref_to_rc(ref.split(':')[1])
    return r1, c1, r2, c2


def _color_of(el) -> Optional[str]:
    """颜色元素 → '#RRGGBB'；theme/indexed/auto 色板不做映射，返回 None 落默认。"""
    if el is None:
        return None
    rgb = el.get('rgb')
    if rgb and len(rgb) >= 6:
        return '#' + rgb[-6:]
    return None


def _border_css(style_name: Optional[str], color_el) -> Optional[str]:
    if not style_name:
        return None
    base = _BORDER_CSS.get(style_name, '1px solid')
    color = _color_of(color_el) or _DEFAULT_BORDER_COLOR
    return f'{base} {color}'


def _parse_shared(data: bytes) -> List[str]:
    """sharedStrings.xml → 字符串池；富文本多 run 拼接为纯文本。"""
    root = ET.fromstring(data)
    return [''.join(t.text or '' for t in si.iter(f'{{{NS_MAIN}}}t'))
            for si in root.findall(f'{{{NS_MAIN}}}si')]


def _parse_styles(data: bytes) -> List[Tuple[CellStyle, int, Optional[str]]]:
    """styles.xml → [(样式, 数字格式号, 自定义格式码)]，下标即 cellXfs 中的 xf 索引。"""
    root = ET.fromstring(data)
    fmt_codes: Dict[int, str] = {}
    for nf in root.iter(f'{{{NS_MAIN}}}numFmt'):
        fmt_codes[int(nf.get('numFmtId'))] = nf.get('formatCode')

    fonts: List[dict] = []
    for f in root.iter(f'{{{NS_MAIN}}}font'):
        font = {'bold': False, 'italic': False, 'color': None}
        for child in f:
            tag = _local(child.tag)
            if tag == 'b':
                font['bold'] = True
            elif tag == 'i':
                font['italic'] = True
            elif tag == 'color':
                font['color'] = _color_of(child)
        fonts.append(font)

    fills: List[Optional[str]] = []
    for fl in root.iter(f'{{{NS_MAIN}}}fill'):
        fill = None
        pf = fl.find(f'{{{NS_MAIN}}}patternFill')
        if pf is not None and pf.get('patternType') == 'solid':
            fill = _color_of(pf.find(f'{{{NS_MAIN}}}fgColor'))
        fills.append(fill)

    borders: List[dict] = []
    for bd in root.iter(f'{{{NS_MAIN}}}border'):
        border = {}
        for side in ('left', 'right', 'top', 'bottom'):
            el = bd.find(f'{{{NS_MAIN}}}{side}')
            border[side] = _border_css(el.get('style') if el is not None else None,
                                       el.find(f'{{{NS_MAIN}}}color') if el is not None else None)
        borders.append(border)

    # cellXfs 与 cellStyleXfs 的子元素同名，必须限定父节点取 cellXfs
    cell_xfs = root.find(f'{{{NS_MAIN}}}cellXfs')
    xfs: List[Tuple[CellStyle, int, Optional[str]]] = []
    if cell_xfs is not None:
        for xf in cell_xfs.findall(f'{{{NS_MAIN}}}xf'):
            style = CellStyle()
            font = fonts[int(xf.get('fontId', 0))] if int(xf.get('fontId', 0)) < len(fonts) else {}
            style.bold = font.get('bold', False)
            style.italic = font.get('italic', False)
            style.font_color = font.get('color')
            fill_id = int(xf.get('fillId', 0))
            style.bg_color = fills[fill_id] if fill_id < len(fills) else None
            border_id = int(xf.get('borderId', 0))
            border = borders[border_id] if border_id < len(borders) else {}
            style.border_left = border.get('left')
            style.border_right = border.get('right')
            style.border_top = border.get('top')
            style.border_bottom = border.get('bottom')
            align = xf.find(f'{{{NS_MAIN}}}alignment')
            if align is not None:
                style.align_h = align.get('horizontal')
                style.align_v = align.get('vertical')
                style.wrap = align.get('wrapText') == '1'
            num_id = int(xf.get('numFmtId', 0))
            xfs.append((style, num_id, fmt_codes.get(num_id)))
    return xfs


def _parse_sheet(data: bytes, xfs, shared: List[str], date1904: bool) -> Sheet:
    """单个 sheetN.xml → Sheet。iterparse 边读边清，200k 行也不会撑爆内存。"""
    sheet = Sheet()
    cur_row = -1
    for _, elem in ET.iterparse(io.BytesIO(data), events=('end',)):
        tag = _local(elem.tag)
        if tag == 'c':
            ref = elem.get('r')
            if ref:  # 无引用的格不参与定位，直接跳过
                r, c = _ref_to_rc(ref)
                cell = _build_cell(elem, xfs, shared, date1904)
                if cell is not None:
                    sheet.cells[(r, c)] = cell
                    sheet.nrows = max(sheet.nrows, r + 1)
                    sheet.ncols = max(sheet.ncols, c + 1)
                cur_row = r
        elif tag == 'mergeCell':
            r1, c1, r2, c2 = _merge_to_rcs(elem.get('ref'))
            sheet.merges.append((r1, c1, r2, c2))
            sheet.nrows = max(sheet.nrows, r2 + 1)
            sheet.ncols = max(sheet.ncols, c2 + 1)
        elif tag == 'col':
            mn, mx = int(elem.get('min', 0)), int(elem.get('max', 0))
            width = float(elem.get('width', 0))
            if mn and width > 0 and elem.get('hidden') != '1':
                for ci in range(mn - 1, min(mx, mn - 1 + _COL_RANGE_CAP)):
                    sheet.col_widths[ci] = width
        elif tag == 'row':
            cur_row = int(elem.get('r', cur_row + 2)) - 1
            elem.clear()
    return sheet


def _build_cell(elem, xfs, shared: List[str], date1904: bool) -> Optional[Cell]:
    """单元格元素 → Cell；空白且无样式的格返回 None（不进模型）。"""
    xf_idx = int(elem.get('s', 0))
    if xf_idx < len(xfs):
        style, num_id, num_code = xfs[xf_idx]
    else:
        style, num_id, num_code = CellStyle(), 0, None
    t = elem.get('t', 'n')
    v_el = elem.find(f'{{{NS_MAIN}}}v')
    is_el = elem.find(f'{{{NS_MAIN}}}is')

    text, raw = '', None
    if t == 's':  # 共享字符串下标
        if v_el is not None and v_el.text:
            idx = int(v_el.text)
            raw = shared[idx] if idx < len(shared) else ''
            text = raw
    elif t == 'inlineStr':  # 内联富文本
        raw = ''.join(x.text or '' for x in is_el.iter(f'{{{NS_MAIN}}}t')) if is_el is not None else ''
        text = raw
    elif t == 'str':  # 公式缓存字符串
        raw = (v_el.text or '') if v_el is not None else ''
        text = raw
    elif t == 'b':
        raw = bool(int(v_el.text)) if v_el is not None and v_el.text else False
        text = format_value(raw)
    elif t == 'e':  # 错误值（#DIV/0! 等）原样展示
        text = (v_el.text or '#VALUE!') if v_el is not None else '#VALUE!'
    else:  # 数字（t 缺省即 'n'），按样式里的数字格式排版；日期序列转 datetime（与 xls 路对齐）
        if v_el is not None and v_el.text:
            raw = float(v_el.text)
            if is_date_fmt(num_id, num_code):
                raw = serial_to_datetime(raw, date1904)
            text = format_value(raw, num_id, num_code, date1904)

    if not text and style == CellStyle():
        return None
    return Cell(text=text, raw=raw, style=style)


def parse_xlsx(path) -> Workbook:
    """xlsx 文件 → Workbook。"""
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        wb_root = ET.fromstring(zf.read('xl/workbook.xml'))
        pr = wb_root.find(f'{{{NS_MAIN}}}workbookPr')
        date1904 = pr is not None and pr.get('date1904') == '1'

        rels: Dict[str, str] = {}
        if 'xl/_rels/workbook.xml.rels' in names:
            for rel in ET.fromstring(zf.read('xl/_rels/workbook.xml.rels')):
                rels[rel.get('Id')] = rel.get('Target')

        shared: List[str] = []
        if 'xl/sharedStrings.xml' in names:
            shared = _parse_shared(zf.read('xl/sharedStrings.xml'))
        xfs = _parse_styles(zf.read('xl/styles.xml')) if 'xl/styles.xml' in names else []

        wb = Workbook()
        for sh in wb_root.iter(f'{{{NS_MAIN}}}sheet'):
            target = rels.get(sh.get(f'{{{NS_OFF_REL}}}id'), '')
            target = target.lstrip('/')  # 绝对 Target（/xl/...）归一为包内路径
            if target and not target.startswith('xl/'):
                target = 'xl/' + target
            sheet = _parse_sheet(zf.read(target), xfs, shared, date1904) if target in names else Sheet()
            sheet.name = sh.get('name', target)
            wb.sheets.append(sheet)
        return wb
