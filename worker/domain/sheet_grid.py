"""表格 HTML 产物的行列标注：解析 FODS 结构 + 扫描 LO HTML，按内容对齐出真实坐标。

LibreOffice 导出的 HTML ``<table>`` 起点不一定是 A1（内容/批注/可见格式都会把
起点往外拉，见 ``ScTable::GetDataStart``），且隐藏行列、隐藏工作表整体跳过，
HTML 自身不带坐标——要让预览页显示与 Excel 一致的行号/列标，需要另取结构：

1. ``parse_fods``：``soffice --convert-to fods``（flat ODS，LO 自己的文档模型）
   流式解析出每个 sheet 的隐藏行列区间、内容单元格坐标与前 N 行文本；
2. ``scan_html_tables``：正则扫描 HTML 的 ``<table>``，取列宽、行数与首部行的
   单元格占位（起始列 + 归一化文本）；
3. ``build_sheet_meta``：把表与 sheet 按内容对齐（HTML 首个非空文本格 ↔ FODS
   同文本位置，候选起点逐一校验），行/列标注以游程编码（RLE）给出；
4. ``sheet_meta_json``：序列化为数字-only JSON，随产物内嵌供页内 JS 建表头。

任何一步对不上都返回 ``None``，调用方退化为顺序编号——绝不影响交付。
本模块为纯函数集合（stdlib only），无副作用，可脱离 LibreOffice 单测。
"""

from __future__ import annotations

import bisect
import json
import re
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from typing import List, Optional, Tuple
from xml.etree import ElementTree as ET

# 校验与文本采集只看首部有限行：LO 的 table 起点在头部，足够对齐且内存有界
SCAN_ROW_LIMIT = 400
TEXT_ROW_LIMIT = 400

_WS_RE = re.compile(r"\s+")
# 属性值里可能带原始 ">"（如 data-sheets-value 的 JSON），标签正则须容忍引号内的 ">"
_TAG_ATTRS = r"(?:[^>\"']|\"[^\"]*\"|'[^']*')*"
_TABLE_TOKEN_RE = re.compile(
    r"<(/?)(table|colgroup|col|thead|tbody|tfoot|tr|td|th)\b(" + _TAG_ATTRS + r")>", re.IGNORECASE
)
_ANY_TAG_RE = re.compile(r"<" + _TAG_ATTRS + r">")
_COMMENT_RE = re.compile(r"<comment\b.*?</comment\s*>", re.IGNORECASE | re.DOTALL)

_INT_ATTR_RES = {
    name: re.compile(r"\b" + name + r"\s*=\s*\"?(\d+)", re.IGNORECASE)
    for name in ("span", "width", "colspan", "rowspan")
}


def _int_attr(attrs: str, name: str) -> int:
    match = _INT_ATTR_RES[name].search(attrs)
    return int(match.group(1)) if match else 0


def _fragment_text(fragment: str) -> str:
    """单元格片段归一化文本：去标签（含 <comment>/<img>/<font>）、反转义、折叠空白。
    与 FODS 侧 _cell_text 同一口径（多段落直接拼接后折叠），保证逐格文本可比。"""
    stripped = _ANY_TAG_RE.sub(" ", _COMMENT_RE.sub(" ", fragment))
    return _WS_RE.sub(" ", unescape(stripped)).strip()


# ---------------------------------------------------------------------------
# FODS（flat ODS）解析
# ---------------------------------------------------------------------------

_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
}
_DRAW_NS = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"


def _q(prefix: str, local: str) -> str:
    return "{%s}%s" % (_NS[prefix], local)


_TABLE_TAG = _q("table", "table")
_SPREADSHEET_TAG = _q("office", "spreadsheet")
_ROW_TAG = _q("table", "table-row")
_CELL_TAG = _q("table", "table-cell")
_COVERED_TAG = _q("table", "covered-table-cell")
_COLUMN_TAG = _q("table", "table-column")
_TEXT_P_TAG = _q("text", "p")
_ANNOTATION_TAG = _q("office", "annotation")
_AUTOSTYLES_TAG = _q("office", "automatic-styles")

_Q_VISIBILITY = _q("table", "visibility")
_Q_ROWS_REPEATED = _q("table", "number-rows-repeated")
_Q_COLS_REPEATED = _q("table", "number-columns-repeated")
_Q_DISPLAY = _q("table", "display")
_Q_NAME = _q("table", "name")
# 注意：table:table 元素上的样式引用是 table:style-name（table 命名空间），
# 与 style:style 元素自身的 style:name 是两回事
_Q_STYLE_NAME = _q("table", "style-name")
_Q_STYLE_NAME_ATTR = _q("style", "name")
_Q_TABLE_PROPS = _q("style", "table-properties")
_Q_VALUE_TYPE = _q("office", "value-type")
_Q_FORMULA = _q("table", "formula")
_Q_TEXT_C = _q("text", "c")

# ODF table:visibility：非 visible 一律按隐藏（collapse=手动隐藏，filter=筛选隐藏；
# LO 仅在行同时 Hidden+Filtered 时写 filter，HTML 导出两者都跳过）
_HIDDEN_VISIBILITIES = {"collapse", "filter"}

# 行/列/格之外读完即丢的大块（内存有界）：设置/样式/元数据/跟踪修订/数据透视等。
# 注意 table-header-rows / table-row-group / table-column-group 不能提前 clear
# 会连带丢掉里面的行/列——它们靠"子元素先处理完再 clear 父元素"自然回收。
_CLEAR_TAGS = {_q("office", name) for name in (
    "settings", "font-face-decls", "styles", "master-styles", "meta",
    "binary-data",
)} | {_q("table", name) for name in (
    "tracked-changes", "data-pilot-tables", "named-expressions",
    "database-ranges", "calc-chain",
)}


def _repeat(elem: ET.Element, attr: str) -> int:
    try:
        return max(1, int(elem.get(attr, "1")))
    except (TypeError, ValueError):
        return 1


def _is_hidden(elem: ET.Element) -> bool:
    return elem.get(_Q_VISIBILITY, "visible") in _HIDDEN_VISIBILITIES


def _inline_text(elem: ET.Element) -> str:
    """text:p 内文本，text:span/text:a 递归，text:s/tab/line-break 还原空白；
    批注文本不在直接子级 text:p 中，自然不计入。"""
    parts = [elem.text or ""]
    for child in elem:
        tag = child.tag
        if tag == _q("text", "line-break"):
            parts.append(" ")
        elif tag == _q("text", "tab"):
            parts.append(" ")
        elif tag == _q("text", "s"):
            try:
                parts.append(" " * max(1, int(child.get(_Q_TEXT_C, "1"))))
            except (TypeError, ValueError):
                parts.append(" ")
        elif tag == _ANNOTATION_TAG:
            pass
        else:
            parts.append(_inline_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _cell_text(cell: ET.Element) -> str:
    """只取直接子级 text:p，折叠空白——与 HTML 侧 _fragment_text 同口径。"""
    paras = [_inline_text(p) for p in cell if p.tag == _TEXT_P_TAG]
    return _WS_RE.sub(" ", "".join(paras)).strip()


def _cell_has_content(cell: ET.Element) -> bool:
    """LO GetDataStart 口径的"有内容"：值/公式/文本/批注算，仅样式的空格、
    covered 合并影格、嵌入图形不算（图形只影响导出区域终点，不影响起点对齐）。"""
    if _Q_VALUE_TYPE in cell.attrib or _Q_FORMULA in cell.attrib:
        return True
    for child in cell:
        if child.tag == _TEXT_P_TAG or child.tag == _ANNOTATION_TAG:
            return True
        if child.tag.endswith("}sparkline"):
            return True
    return False


@dataclass
class SheetInfo:
    """一个 sheet 的结构：隐藏行/列区间 + 内容坐标范围 + 前 N 个内容行的文本。

    行列下标一律 0 基（FODS 游标口径），仅在 ``visible_rows`` 输出时转 1 基行号。
    """

    name: str
    style: str = ""
    hidden: bool = False
    # [(起点, 连续数)]，finalize 后有序且互不重叠
    hidden_rows: List[Tuple[int, int]] = field(default_factory=list)
    hidden_cols: List[Tuple[int, int]] = field(default_factory=list)
    # {行0基: {列0基: 文本}}：仅非空文本、最多 TEXT_ROW_LIMIT 行
    first_rows: dict = field(default_factory=dict)
    # 内容最小/最大坐标（0 基）。min_* 含隐藏行列里的内容——与 LO GetDataStart
    # 的取法一致，再由 content_min_origin 跳过开头的隐藏行列
    min_row: Optional[int] = None
    min_col: Optional[int] = None
    max_visible_row: int = -1
    max_visible_col: int = -1

    def add_content_row(
        self, start: int, repeat: int, cells: List[Tuple[int, str]], hidden: bool, limit: int
    ) -> None:
        if self.min_row is None or start < self.min_row:
            self.min_row = start
        for col, _text in cells:
            if self.min_col is None or col < self.min_col:
                self.min_col = col
        if not hidden:
            visible = [(c, t) for c, t in cells if t and not _in_ranges(self.hidden_cols, c)]
            if visible:
                if start + repeat - 1 > self.max_visible_row:
                    self.max_visible_row = start + repeat - 1
                for col, _text in visible:
                    if col > self.max_visible_col:
                        self.max_visible_col = col
        for i in range(repeat):
            if len(self.first_rows) >= limit:
                break
            row = start + i
            if row not in self.first_rows:
                self.first_rows[row] = {c: t for c, t in cells if t}

    def finalize(self) -> None:
        """解析结束后调用：合并相邻/重叠的隐藏区间（visible_runs 依赖不 touching）。"""
        self.hidden_rows = _merge_runs(self.hidden_rows)
        self.hidden_cols = _merge_runs(self.hidden_cols)

    # -- 隐藏判定 -----------------------------------------------------------

    def is_hidden_row(self, row: int) -> bool:
        return _in_ranges(self.hidden_rows, row)

    def is_hidden_col(self, col: int) -> bool:
        return _in_ranges(self.hidden_cols, col)

    # -- 可见游标 -----------------------------------------------------------

    def visible_rows(self, start: int, count: int) -> List[Tuple[int, int]]:
        """从 0 基 start 起前 count 个可见行，返回 1 基行号游程 [(首行号, 连续数)]。"""
        return [(s + 1, n) for s, n in _visible_runs(self.hidden_rows, start, count)]

    def visible_cols(self, start: int, count: int) -> List[Tuple[int, int]]:
        """从 0 基 start 起前 count 个可见列，返回 0 基列号游程 [(首列, 连续数)]。"""
        return _visible_runs(self.hidden_cols, start, count)

    def shift_up(self, row: int, steps: int) -> Optional[int]:
        """从 0 基 row 往上数 steps 个可见行（跳过隐藏行），越界返回 None。"""
        return _shift_visible(self.hidden_rows, row, steps)

    def shift_left(self, col: int, steps: int) -> Optional[int]:
        return _shift_visible(self.hidden_cols, col, steps)

    # -- 对齐辅助 -----------------------------------------------------------

    def first_nonempty_visible_row(self) -> Optional[int]:
        """首个"可见行且可见列上有非空文本"的行（0 基）。"""
        for row in sorted(self.first_rows):
            if self.is_hidden_row(row):
                continue
            if any(t for c, t in self.first_rows[row].items() if not self.is_hidden_col(c)):
                return row
        return None

    def row_cells(self, row: int) -> dict:
        """某行的非空文本格（0 基列 → 文本），剔除隐藏列。"""
        return {
            c: t
            for c, t in self.first_rows.get(row, {}).items()
            if t and not self.is_hidden_col(c)
        }

    def content_min_origin(self) -> Optional[Tuple[int, int]]:
        """内容最小坐标对应的可见起点（行, 列），对应 LO 的 GetDataStart +
        TrimDataArea（跳过开头的隐藏行列）。"""
        if self.min_row is None or self.min_col is None:
            return None
        row = _first_visible_at_or_after(self.hidden_rows, self.min_row)
        col = _first_visible_at_or_after(self.hidden_cols, self.min_col)
        if row is None or col is None:
            return None
        return row, col


def _merge_runs(ranges: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """区间按起点排序并合并相邻/重叠段（visible_runs 依赖互不 touching）。"""
    merged: List[Tuple[int, int]] = []
    for start, count in sorted(ranges):
        if count <= 0:
            continue
        if merged and start <= merged[-1][0] + merged[-1][1]:
            prev_start, prev_count = merged[-1]
            merged[-1] = (prev_start, max(prev_count, start + count - prev_start))
        else:
            merged.append((start, count))
    return merged


def _in_ranges(ranges: List[Tuple[int, int]], index: int) -> bool:
    """下标是否落在任一隐藏区间内。区间量级极小（每 sheet 几段），线性扫描
    足够，且不依赖 finalize——解析期间 add_content_row 就要查隐藏列。"""
    for start, count in ranges:
        if start <= index < start + count:
            return True
        if start > index:
            break  # 区间按起点升序
    return False


def _visible_runs(ranges: List[Tuple[int, int]], start: int, count: int) -> List[Tuple[int, int]]:
    """从 start 起前 count 个可见下标的游程 [(首, 连续数)]；start 落在隐藏段内
    则顺延到段后（等价 LO FirstVisibleRow/TrimDataArea 的起点规则）。
    调用前置条件：ranges 已 finalize（升序且互不 touching）。"""
    starts = [r[0] for r in ranges]
    runs: List[Tuple[int, int]] = []
    cur, left = start, count
    while left > 0:
        j = bisect.bisect_right(starts, cur) - 1
        if j >= 0 and cur < ranges[j][0] + ranges[j][1]:
            cur = ranges[j][0] + ranges[j][1]
        nxt = bisect.bisect_left(starts, cur + 1)
        end = ranges[nxt][0] if nxt < len(ranges) else cur + left
        step = min(left, end - cur)
        if step <= 0:  # 防御：异常区间不死循环
            break
        runs.append((cur, step))
        cur += step
        left -= step
    return runs


def _shift_visible(ranges: List[Tuple[int, int]], index: int, steps: int) -> Optional[int]:
    """从 index 起往回数 steps 个可见下标（跳过隐藏段），越界返回 None。"""
    starts = [r[0] for r in ranges]
    for _ in range(steps):
        index -= 1
        j = bisect.bisect_right(starts, index) - 1
        if j >= 0 and ranges[j][0] <= index < ranges[j][0] + ranges[j][1]:
            index = ranges[j][0] - 1
        if index < 0:
            return None
    return index


def _first_visible_at_or_after(ranges: List[Tuple[int, int]], index: int) -> Optional[int]:
    """首个 >= index 的可见下标（落在隐藏段内则取段后第一个）。"""
    starts = [r[0] for r in ranges]
    j = bisect.bisect_right(starts, index) - 1
    if j >= 0 and index < ranges[j][0] + ranges[j][1]:
        return ranges[j][0] + ranges[j][1]
    return index


def parse_fods(path: Path, *, text_row_limit: int = TEXT_ROW_LIMIT) -> List[SheetInfo]:
    """流式解析 flat ODS：每个 table:table 一个 SheetInfo（含隐藏工作表）。

    大 repeat 计数（LO 尾部空行列可达十万级）只做游标算术，不物化；图片 base64、
    样式、批注等大子树读完即 clear，内存与最长单元素相关而与文件大小无关。
    """
    sheets: List[SheetInfo] = []
    hidden_table_styles: set = set()
    stack: List[ET.Element] = []
    cur: Optional[SheetInfo] = None
    in_auto_styles = False
    nested_tables = 0  # 非工作表的嵌套 table:table 深度（图表/OLE 内部数据表）
    row_cursor = 0  # 行游标（跨行累计）
    col_def_cursor = 0  # 列定义游标（table:table-column，与行内单元格相互独立）
    cell_cursor = 0  # 行内单元格游标（每行归零）
    row_cells: List[Tuple[int, str]] = []

    for event, elem in ET.iterparse(str(path), events=("start", "end")):
        tag = elem.tag
        if event == "start":
            if tag == _TABLE_TAG:
                # 只有 office:spreadsheet 的直接子元素才是工作表；嵌套的
                # table:table（图表/OLE 对象内部的数据表）不是 sheet，整体跳过，
                # 否则它会顶掉当前 sheet、把后续行列号全带偏。
                parent = stack[-1] if stack else None
                if parent is not None and parent.tag == _SPREADSHEET_TAG:
                    cur = SheetInfo(
                        name=elem.get(_Q_NAME, ""),
                        style=elem.get(_Q_STYLE_NAME, ""),
                        # LO 实际经表样式标隐藏（taN + table:display="false"），
                        # 直接属性写法一并兼容
                        hidden=elem.get(_Q_DISPLAY) == "false",
                    )
                    sheets.append(cur)
                    row_cursor = col_def_cursor = cell_cursor = 0
                    row_cells = []
                else:
                    nested_tables += 1
            elif tag == _AUTOSTYLES_TAG:
                in_auto_styles = True
            stack.append(elem)
            continue

        stack.pop()
        if in_auto_styles:
            if tag == _AUTOSTYLES_TAG:
                in_auto_styles = False
            elif tag == _Q_TABLE_PROPS and elem.get(_Q_DISPLAY) == "false":
                # 隐藏工作表 = 表样式带 table:display="false"。判定必须在
                # table-properties 的结束事件做：子元素先于 style:style 结束、
                # 结束即被 clear，等父元素结束时属性已没了；父节点在栈顶
                parent = stack[-1] if stack else None
                if parent is not None:
                    hidden_table_styles.add(parent.get(_Q_STYLE_NAME_ATTR, ""))
            elem.clear()
            continue

        if tag == _TABLE_TAG:
            if nested_tables > 0:
                # 嵌套表结束：不碰当前 sheet
                nested_tables -= 1
                elem.clear()
                continue
            if cur is not None:
                if cur.style and cur.style in hidden_table_styles:
                    cur.hidden = True
                cur.finalize()
            cur = None
            elem.clear()
            continue

        if cur is None:
            if tag in _CLEAR_TAGS or tag.startswith(_DRAW_NS):
                elem.clear()
            continue

        if tag == _COLUMN_TAG:
            # 列可能嵌在 table-header-columns / table-column-group 里，按文档序统一计数
            repeat = _repeat(elem, _Q_COLS_REPEATED)
            if not nested_tables:
                if _is_hidden(elem):
                    cur.hidden_cols.append((col_def_cursor, repeat))
                col_def_cursor += repeat
            elem.clear()
        elif tag == _ROW_TAG:
            if nested_tables:
                # 嵌套表（图表内部）的行不计入 sheet，只丢内存
                elem.clear()
                continue
            repeat = _repeat(elem, _Q_ROWS_REPEATED)
            hidden = _is_hidden(elem)
            if row_cells:
                cur.add_content_row(row_cursor, repeat, row_cells, hidden, text_row_limit)
            if hidden:
                cur.hidden_rows.append((row_cursor, repeat))
            row_cursor += repeat
            row_cells = []
            cell_cursor = 0
            elem.clear()
            if stack:
                # 丢掉父节点里已处理的行壳，长表内存 O(1)
                del stack[-1][:]
        elif tag in (_CELL_TAG, _COVERED_TAG):
            repeat = _repeat(elem, _Q_COLS_REPEATED)
            if tag == _CELL_TAG and not nested_tables and _cell_has_content(elem):
                text = _cell_text(elem)
                # 内容格的 repeat 都是有限小值，逐格展开
                row_cells.extend((cell_cursor + k, text) for k in range(repeat))
            if not nested_tables:
                cell_cursor += repeat
            elem.clear()
        elif tag in _CLEAR_TAGS or tag.startswith(_DRAW_NS):
            elem.clear()

    return sheets


# ---------------------------------------------------------------------------
# HTML <table> 扫描
# ---------------------------------------------------------------------------


@dataclass
class HtmlCell:
    col: int  # 占位后的起始列（0 基）
    colspan: int
    rowspan: int
    text: str = ""


@dataclass
class HtmlRow:
    idx: int  # 全表行号（0 基）
    cells: List[HtmlCell] = field(default_factory=list)


@dataclass
class HtmlTable:
    widths: List[int] = field(default_factory=list)  # colgroup/col 展开的每列宽（px，0=未给）
    row_count: int = 0
    rows: List[HtmlRow] = field(default_factory=list)  # 仅前 SCAN_ROW_LIMIT 行
    _cover: List[int] = field(default_factory=list, repr=False)  # 列 j 被上方 rowspan 覆盖到的行（不含）
    max_extent: int = 0  # 占位后的最大列数（colspan 越出 colgroup 时 > len(widths)）
    overhang: int = 0  # rowspan 越过最后一行的行数

    def first_nonempty_cell(self) -> Optional[Tuple[int, int, str]]:
        """首个非空文本格 (行0基, 列0基, 文本)，行序优先、行内按起始列序。"""
        for row in self.rows:
            for cell in sorted(row.cells, key=lambda c: c.col):
                if cell.text:
                    return row.idx, cell.col, cell.text
        return None


def _place_cell(table: HtmlTable, row: HtmlRow, cell: HtmlCell) -> None:
    """按 rowspan 占位求起始列：跳过被上方 rowspan 覆盖的列，登记本格覆盖范围。"""
    cover = table._cover
    j = 0
    while j < len(cover) and cover[j] > row.idx:
        j += 1
    cell.col = j
    end = row.idx + cell.rowspan
    for k in range(j, j + cell.colspan):
        if k < len(cover):
            cover[k] = max(cover[k], end)
        else:
            cover.append(end)
    row.cells.append(cell)
    if j + cell.colspan > table.max_extent:
        table.max_extent = j + cell.colspan


def scan_html_tables(path: Path, *, scan_row_limit: int = SCAN_ROW_LIMIT) -> List[HtmlTable]:
    """正则扫描 LO 导出的 HTML：列宽游程展开、行计数与首部行的占位单元格。

    LO 的 Calc HTML 不嵌套 table；解析按深度跳过嵌套表以防万一。只保留前
    scan_row_limit 行的单元格——对齐校验只需要头部。
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    tables: List[HtmlTable] = []
    table: Optional[HtmlTable] = None
    depth = 0
    section = ""
    row: Optional[HtmlRow] = None
    cell: Optional[HtmlCell] = None
    cell_start = 0

    for match in _TABLE_TOKEN_RE.finditer(text):
        closing = bool(match.group(1))
        tag = match.group(2).lower()
        attrs = match.group(3) or ""

        if tag == "table":
            if closing:
                depth -= 1
            else:
                depth += 1
                if depth == 1:
                    table = HtmlTable()
                    tables.append(table)
            continue
        if table is None or depth != 1:
            continue

        if tag in ("thead", "tbody", "tfoot"):
            section = "" if closing else tag
            continue
        if tag in ("colgroup", "col"):
            # LO 写 <colgroup span=N width=W>；兼容 <col> 子元素写法
            if not closing:
                span = max(1, _int_attr(attrs, "span"))
                width = _int_attr(attrs, "width")
                table.widths.extend([width] * span)
            continue
        if tag == "tr":
            if closing:
                if section != "tfoot":
                    table.row_count += 1
                row = None
            elif section != "tfoot":
                row = HtmlRow(idx=table.row_count)
                if table.row_count < scan_row_limit:
                    table.rows.append(row)
            continue
        if tag in ("td", "th"):
            if closing:
                if cell is not None and row is not None:
                    cell.text = _fragment_text(text[cell_start:match.start()])
                    _place_cell(table, row, cell)
                cell = None
            else:
                colspan = max(1, _int_attr(attrs, "colspan"))
                rowspan = max(1, _int_attr(attrs, "rowspan"))
                cell = HtmlCell(col=0, colspan=colspan, rowspan=rowspan)
                cell_start = match.end()
            continue

    for parsed in tables:
        if parsed._cover:
            parsed.overhang = max(0, max(parsed._cover) - parsed.row_count)
    return tables


# ---------------------------------------------------------------------------
# 表 ↔ sheet 对齐
# ---------------------------------------------------------------------------


@dataclass
class TableMeta:
    """一个 HTML table 的行列标注（游程编码）。

    rows：1 基 Excel 行号游程；cols：0 基列号游程；extra：rowspan 越过最后一行
    的行数（页内 JS 据此补幽灵行，行号顺延）；verified：文本校验是否通过。
    """

    sheet_index: int
    rows: List[Tuple[int, int]]
    cols: List[Tuple[int, int]]
    extra: int = 0
    verified: bool = False


def _expand_runs(runs: List[Tuple[int, int]]) -> List[int]:
    out: List[int] = []
    for start, count in runs:
        out.extend(range(start, start + count))
    return out


def _verify(table: HtmlTable, sheet: SheetInfo, meta: TableMeta) -> bool:
    """结构 + 文本双校验：标注范围须覆盖 sheet 的全部可见内容，且 HTML 首部
    每个非空格在 FODS 映射位置有相同文本（HTML ⊆ FODS：图形覆盖格、数字格式
    差异会让反向校验误杀；起点/配对错误则必然失配）。
    注意 meta.rows 是 1 基行号，first_rows 键与 max_visible_row 是 0 基。"""
    rows = _expand_runs(meta.rows)
    cols = _expand_runs(meta.cols)
    if not rows or not cols:
        return False
    if sheet.max_visible_row > rows[-1] - 1 or sheet.max_visible_col > cols[-1]:
        return False
    checked = 0
    for i, row in enumerate(table.rows):
        if i >= len(rows):
            break
        fods_row = sheet.first_rows.get(rows[i] - 1)
        for cell in row.cells:
            if not cell.text:
                continue
            if cell.col >= len(cols) or fods_row is None:
                return False
            if fods_row.get(cols[cell.col]) != cell.text:
                return False
            checked += 1
    return checked > 0


def _align(table: HtmlTable, sheet: SheetInfo, sheet_index: int) -> Optional[TableMeta]:
    """候选起点逐一校验：HTML 首个非空文本格 ↔ FODS 首个可见非空文本行中同
    文本的格（重复文本逐个当候选），起点 = 各自往回数等量可见行/列；另设内容
    最小坐标候选。全部失配则退化为内容最小坐标（未校验）。"""
    if sheet.min_row is None:
        return None  # 空 sheet：LO 不会为它导出表
    total_rows = table.row_count + table.overhang
    total_cols = max(len(table.widths), table.max_extent)
    if total_rows <= 0 or total_cols <= 0:
        return None

    candidates: List[Tuple[int, int]] = []
    first = table.first_nonempty_cell()
    fods_first_row = sheet.first_nonempty_visible_row()
    if first is not None and fods_first_row is not None:
        for col, text in sorted(sheet.row_cells(fods_first_row).items()):
            if text == first[2]:
                row0 = sheet.shift_up(fods_first_row, first[0])
                col0 = sheet.shift_left(col, first[1])
                if row0 is not None and col0 is not None:
                    candidates.append((row0, col0))
    origin = sheet.content_min_origin()
    if origin is not None:
        candidates.append(origin)

    seen = set()
    for row0, col0 in candidates:
        if (row0, col0) in seen:
            continue
        seen.add((row0, col0))
        meta = TableMeta(
            sheet_index=sheet_index,
            rows=sheet.visible_rows(row0, total_rows),
            cols=sheet.visible_cols(col0, total_cols),
            extra=table.overhang,
        )
        if _verify(table, sheet, meta):
            meta.verified = True
            return meta

    if origin is not None:
        return TableMeta(
            sheet_index=sheet_index,
            rows=sheet.visible_rows(origin[0], total_rows),
            cols=sheet.visible_cols(origin[1], total_cols),
            extra=table.overhang,
        )
    return None


def build_sheet_meta(
    tables: List[HtmlTable], sheets: List[SheetInfo]
) -> List[Optional[TableMeta]]:
    """第 i 个表 ↔ 自上而下首个能校验通过的未消费 sheet（隐藏/空 sheet 自然
    跳过）。配不上或无列宽信息 → None（页内 JS 退化为顺序编号）。"""
    result: List[Optional[TableMeta]] = []
    lower = 0
    for table in tables:
        meta = None
        if table.widths and table.row_count > 0:
            for idx in range(lower, len(sheets)):
                if sheets[idx].hidden:
                    continue
                meta = _align(table, sheets[idx], idx)
                if meta is not None:
                    break
        result.append(meta)
        if meta is not None:
            lower = meta.sheet_index + 1
    return result


def sheet_meta_json(metas: List[Optional[TableMeta]]) -> str:
    """数字-only 紧凑 JSON（不会出现 </script>，仍防御性转义 "</"）。"""
    payload = {
        "v": 1,
        "tables": [
            {
                "rows": [[start, count] for start, count in meta.rows],
                "cols": [[start, count] for start, count in meta.cols],
                "extra": meta.extra,
            }
            if meta is not None
            else None
            for meta in metas
        ],
    }
    return json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
