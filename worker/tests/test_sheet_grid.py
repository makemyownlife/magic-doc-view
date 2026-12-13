"""sheet_grid 纯函数测试：手写 FODS / HTML 夹具，不依赖 LibreOffice。

夹具结构对照真实 LO 26.8 导出（见 docs/04 与探针记录）：
- 隐藏工作表经表样式 taN + style:table-properties[@table:display=false] 标注；
- 隐藏行/列写 table:visibility="collapse"（筛选隐藏为 "filter"）；
- 尾部空列以 table:number-columns-repeated 大数收尾。
"""

import tempfile
import unittest
from pathlib import Path

from domain.sheet_grid import (
    SheetInfo,
    build_sheet_meta,
    parse_fods,
    scan_html_tables,
    sheet_meta_json,
)

ODF_NS = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
    'xmlns:chart="urn:oasis:names:tc:opendocument:xmlns:chart:1.0"'
)


def fods_doc(tables_xml: str, auto_styles: str = "") -> str:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><office:document {ODF_NS} office:version="1.2">'
        f"<office:automatic-styles>{auto_styles}</office:automatic-styles>"
        f"<office:body><office:spreadsheet>{tables_xml}</office:spreadsheet></office:body>"
        "</office:document>"
    )


def cell(text: str = "", value_type: str = "string", extra_attrs: str = "", body: str = "") -> str:
    """内容格：有 text 即带 text:p（与 LO 一致，值格必有 text:p 输出）。"""
    attrs = f' office:value-type="{value_type}"' if text or body else ""
    inner = body or (f"<text:p>{text}</text:p>" if text else "")
    return f"<table:table-cell{attrs}{extra_attrs}>{inner}</table:table-cell>"


def write(tmp: str, name: str, content: str) -> Path:
    path = Path(tmp) / name
    path.write_text(content, encoding="utf-8")
    return path


class ParseFodsTest(unittest.TestCase):
    def test_origin_c5_with_hidden_row_and_col(self):
        """数据从 C5 开始 + 第 3 行隐藏 + B 列隐藏（探针 origin.xlsx 的结构）。"""
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="Sheet1" table:style-name="ta1">'
                "<table:table-column/>"
                '<table:table-column table:visibility="collapse"/>'
                "<table:table-column/>"
                "<table:table-column/>"
                '<table:table-column table:number-columns-repeated="16380"/>'
                '<table:table-row table:number-rows-repeated="2">'
                '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
                '<table:table-row table:visibility="collapse">'
                + cell("hidden") + '<table:table-cell table:number-columns-repeated="16383"/>'
                "</table:table-row>"
                "<table:table-row>"
                '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
                "<table:table-row>"
                '<table:table-cell table:number-columns-repeated="2"/>'
                + cell("标题") + cell("45", value_type="float")
                + '<table:table-cell table:number-columns-repeated="16380"/>'
                "</table:table-row>"
                "<table:table-row>"
                '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
                "<table:table-row>"
                + cell("合计")
                + "<table:table-cell/>"
                + cell("7", value_type="float")
                + "<table:table-cell/>"
                + '<table:table-cell table:number-columns-repeated="16380"/>'
                "</table:table-row></table:table>"))
            sheet = parse_fods(path)[0]
        self.assertEqual(sheet.name, "Sheet1")
        self.assertFalse(sheet.hidden)
        self.assertEqual(sheet.hidden_rows, [(2, 1)])
        self.assertEqual(sheet.hidden_cols, [(1, 1)])
        self.assertEqual(sheet.min_row, 2)   # 隐藏行里的内容也拉低 min（GetDataStart 口径）
        self.assertEqual(sheet.min_col, 0)
        self.assertEqual(sheet.max_visible_row, 6)
        self.assertEqual(sheet.max_visible_col, 3)
        # 可见行游标跳过隐藏行 3（输出为 1 基行号）；列游标跳过隐藏列 B
        self.assertEqual(sheet.visible_rows(2, 4), [(4, 4)])
        self.assertEqual(sheet.visible_cols(0, 3), [(0, 1), (2, 2)])

    def test_filtered_row_is_hidden(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="S">'
                "<table:table-column/>"
                '<table:table-row table:visibility="filter">' + cell("r") + "</table:table-row>"
                "<table:table-row>" + cell("v") + "</table:table-row>"
                "</table:table>"))
            sheet = parse_fods(path)[0]
        self.assertEqual(sheet.hidden_rows, [(0, 1)])
        self.assertEqual(sheet.first_nonempty_visible_row(), 1)

    def test_hidden_sheet_via_style_and_direct_attr(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="A" table:style-name="ta9">'
                "<table:table-column/><table:table-row>" + cell("a") + "</table:table-row></table:table>"
                '<table:table table:name="B" table:display="false">'
                "<table:table-column/><table:table-row>" + cell("b") + "</table:table-row></table:table>",
                auto_styles=(
                    '<style:style style:name="ta9" style:family="table">'
                    '<style:table-properties table:display="false"/>'
                    "</style:style>")))
            sheets = parse_fods(path)
        self.assertTrue(sheets[0].hidden)  # 经表样式判定
        self.assertTrue(sheets[1].hidden)  # 直接属性判定

    def test_repeated_counts_are_arithmetic(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="S">'
                '<table:table-column table:number-columns-repeated="16384"/>'
                '<table:table-row table:number-rows-repeated="1048575">'
                '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
                "<table:table-row>"
                '<table:table-cell table:number-columns-repeated="16383"/>'
                + cell("tail")
                + "</table:table-row></table:table>"))
            sheet = parse_fods(path)[0]  # 大 repeat 只做游标算术，瞬间完成
        self.assertEqual(sheet.min_row, 1048575)
        self.assertEqual(sheet.min_col, 16383)
        self.assertEqual(sheet.max_visible_row, 1048575)
        self.assertEqual(sheet.max_visible_col, 16383)
        self.assertEqual(sheet.first_rows.get(1048575), {16383: "tail"})

    def test_annotation_only_cell_is_content_without_text(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="S">'
                "<table:table-column/>"
                "<table:table-row>"
                "<table:table-cell>"
                "<office:annotation><text:p>note</text:p></office:annotation>"
                "</table:table-cell>"
                "</table:table-row></table:table>"))
            sheet = parse_fods(path)[0]
        self.assertEqual(sheet.min_row, 0)   # 批注算内容（拉低起点）
        self.assertEqual(sheet.min_col, 0)
        self.assertEqual(sheet.first_rows.get(0), {})  # 无文本

    def test_styled_empty_and_covered_cells_are_not_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="S">'
                "<table:table-column/>"
                "<table:table-row>"
                '<table:table-cell table:style-name="ce1"/>'
                "<table:covered-table-cell/>"
                "</table:table-row></table:table>"))
            sheet = parse_fods(path)[0]
        self.assertIsNone(sheet.min_row)
        self.assertIsNone(sheet.min_col)
        self.assertEqual(sheet.first_rows, {})

    def test_rows_in_header_rows_and_groups_counted_in_order(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="S">'
                "<table:table-column/>"
                "<table:table-header-rows>"
                "<table:table-row>" + cell("h1") + "</table:table-row>"
                "</table:table-header-rows>"
                "<table:table-row-group>"
                "<table:table-row>" + cell("d1") + "</table:table-row>"
                "</table:table-row-group>"
                "</table:table>"))
            sheet = parse_fods(path)[0]
        self.assertEqual(sheet.first_rows[0], {0: "h1"})
        self.assertEqual(sheet.first_rows[1], {0: "d1"})
        self.assertEqual(sheet.first_nonempty_visible_row(), 0)

    def test_nested_table_in_chart_cell_is_not_a_sheet(self):
        """图表/OLE 对象内部会带一张 <table:table>（LO 图表的 local-table）：
        它不是工作表，不能顶掉当前 sheet，也不能把行/列游标带偏。"""
        chart_table = (
            '<table:table table:name="local-table">'
            "<table:table-column/>"
            "<table:table-row>" + cell("图表数据") + "</table:table-row>"
            "<table:table-row>" + cell("更多数据") + "</table:table-row>"
            "</table:table>"
        )
        chart_cell = (
            "<table:table-cell>"
            "<draw:frame><chart:chart>" + chart_table + "</chart:chart></draw:frame>"
            "</table:table-cell>"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.fods", fods_doc(
                '<table:table table:name="S1">'
                "<table:table-column/>"
                "<table:table-row>" + cell("A1") + "</table:table-row>"
                "<table:table-row>" + chart_cell + "</table:table-row>"
                "<table:table-row>" + cell("A3") + "</table:table-row>"
                "</table:table>"
                '<table:table table:name="S2">'
                "<table:table-column/>"
                "<table:table-row>" + cell("B1") + "</table:table-row>"
                "</table:table>"))
            sheets = parse_fods(path)
        self.assertEqual([s.name for s in sheets], ["S1", "S2"])
        # 图表格所在的行仍占一行号：A3 落在第 3 行（0 基 2）
        self.assertEqual(sorted(sheets[0].first_rows), [0, 2])
        self.assertEqual(sheets[0].first_rows[2], {0: "A3"})
        # 图表内部数据不混进 sheet
        texts = [t for row in sheets[0].first_rows.values() for t in row.values()]
        self.assertNotIn("图表数据", texts)
        self.assertNotIn("更多数据", texts)


class ScanHtmlTablesTest(unittest.TestCase):
    def test_lo_style_table_structure(self):
        """未加引号属性、&quot; 实体、<comment>、<font>、rowspan 越出末行、缺 <td>。"""
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.html", """<html><body>
<table cellspacing="0" border="0">
\t<colgroup span="2" width="72"></colgroup>
\t<colgroup width="105"></colgroup>
\t<tr>
\t\t<td style="border-top: 1px solid #000" colspan=3 height="18" align="center" bgcolor="#FFFF00" data-sheets-value="{ &quot;1&quot;: 2, &quot;2&quot;: &quot;标题&quot;}"><b><font color="#000000">标题</font></b></td>
\t</tr>
\t<tr>
\t\t<td align="right" sdval="45" sdnum="2052;"><font face="Liberation Sans">45</font></td>
\t\t<td align="right">6.76%</td>
\t\t<td align="left"><comment indicator="x">note</comment><br></td>
\t</tr>
\t<tr>
\t\t</tr>
</table>
</body></html>""")
            tables = scan_html_tables(path)
        self.assertEqual(len(tables), 1)
        table = tables[0]
        self.assertEqual(table.widths, [72, 72, 105])
        self.assertEqual(table.row_count, 3)
        self.assertEqual(table.max_extent, 3)
        self.assertEqual(table.overhang, 0)
        first = table.first_nonempty_cell()
        self.assertEqual(first, (0, 0, "标题"))
        # 合并格占位列 0，跨 3 列；第二行含 <comment> 的格占位保留（文本为空）
        self.assertEqual(table.rows[0].cells[0].col, 0)
        self.assertEqual(table.rows[0].cells[0].colspan, 3)
        self.assertEqual([(c.col, c.text) for c in table.rows[1].cells],
                         [(0, "45"), (1, "6.76%"), (2, "")])
        self.assertEqual(table.rows[2].cells, [])

    def test_rowspan_past_last_row_counts_overhang(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(directory, "a.html", """<html><body><table>
<colgroup width="64"></colgroup><colgroup width="64"></colgroup>
<tr><td rowspan=20>big</td></tr>
<tr></tr>
</table></body></html>""")
            tables = scan_html_tables(path)
        self.assertEqual(tables[0].row_count, 2)
        self.assertEqual(tables[0].overhang, 18)  # rowspan 越过末行 18 行


class BuildSheetMetaTest(unittest.TestCase):
    def _origin_fixture(self):
        """探针 origin.xlsx 的手写版：C5 起点 + 隐藏行/列 + 合并表 + 隐藏表。"""
        fods = fods_doc(
            '<table:table table:name="Sheet1" table:style-name="ta1">'
            "<table:table-column/>"
            '<table:table-column table:visibility="collapse"/>'
            "<table:table-column/>"
            "<table:table-column/>"
            '<table:table-column table:number-columns-repeated="16380"/>'
            '<table:table-row table:number-rows-repeated="2">'
            '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
            '<table:table-row table:visibility="collapse">'
            + cell("hidden") + '<table:table-cell table:number-columns-repeated="16383"/>'
            "</table:table-row>"
            "<table:table-row>"
            '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
            "<table:table-row>"
            '<table:table-cell table:number-columns-repeated="2"/>'
            + cell("标题") + cell("45", value_type="float")
            + '<table:table-cell table:number-columns-repeated="16380"/>'
            "</table:table-row>"
            "<table:table-row>"
            '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
            "<table:table-row>"
            + cell("合计") + "<table:table-cell/>" + cell("7", value_type="float")
            + "<table:table-cell/>"
            + '<table:table-cell table:number-columns-repeated="16380"/>'
            "</table:table-row></table:table>"
            '<table:table table:name="Merged" table:style-name="ta2">'
            '<table:table-column table:number-columns-repeated="2"/>'
            '<table:table-column table:number-columns-repeated="16382"/>'
            "<table:table-row>"
            + cell("x", extra_attrs=' table:number-columns-spanned="2" table:number-rows-spanned="2"')
            + "</table:table-row>"
            "<table:table-row>"
            "<table:covered-table-cell table:number-columns-repeated=\"2\"/>"
            '<table:table-cell table:number-columns-repeated="16382"/>'
            "</table:table-row></table:table>"
            '<table:table table:name="Hidden" table:style-name="ta3">'
            '<table:table-column table:number-columns-repeated="16384"/>'
            "<table:table-row>" + cell("secret") + "</table:table-row></table:table>",
            auto_styles=(
                '<style:style style:name="ta1" style:family="table">'
                '<style:table-properties table:display="true"/></style:style>'
                '<style:style style:name="ta2" style:family="table">'
                '<style:table-properties table:display="true"/></style:style>'
                '<style:style style:name="ta3" style:family="table">'
                '<style:table-properties table:display="false"/></style:style>'))
        html = """<html><body>
<A NAME="table0"><h1>Sheet 1: <em>Sheet1</em></h1></A>
<table cellspacing="0" border="0">
\t<colgroup width="64"></colgroup>
\t<colgroup width="181"></colgroup>
\t<colgroup width="64"></colgroup>
\t<tr><td height="17" align="left"><br></td><td align="left"><br></td><td align="left"><br></td></tr>
\t<tr><td height="17" align="left"><br></td><td align="left">标题</td><td align="right">45</td></tr>
\t<tr><td height="17" align="left"><br></td><td align="left"><br></td><td align="left"><br></td></tr>
\t<tr><td height="17" align="left">合计</td><td align="right">7</td><td align="left"><br></td></tr>
</table>
<hr>
<A NAME="table1"><h1>Sheet 2: <em>Merged</em></h1></A>
<table cellspacing="0" border="0">
\t<colgroup span="2" width="64"></colgroup>
\t<tr><td colspan=2 rowspan=2 height="34" align="left">x</td></tr>
\t<tr></tr>
</table>
</body></html>"""
        return fods, html

    def test_aligns_true_coordinates(self):
        with tempfile.TemporaryDirectory() as directory:
            fods_path = write(directory, "a.fods", self._origin_fixture()[0])
            html_path = write(directory, "a.html", self._origin_fixture()[1])
            metas = build_sheet_meta(scan_html_tables(html_path), parse_fods(fods_path))
        self.assertEqual(len(metas), 2)
        # Sheet1：导出表 4 行 3 列 ↔ 可见行 4-7（行 3 隐藏）× 列 A、C-D（B 隐藏）
        self.assertEqual(metas[0].rows, [(4, 4)])
        self.assertEqual(metas[0].cols, [(0, 1), (2, 2)])
        self.assertTrue(metas[0].verified)
        # Merged：A1:B2 一格 → 行 1-2、列 A-B；第二个空 <tr> 不产生行号错位
        self.assertEqual(metas[1].rows, [(1, 2)])
        self.assertEqual(metas[1].cols, [(0, 2)])
        self.assertTrue(metas[1].verified)
        # 隐藏工作表不占表位
        self.assertTrue(all(m.sheet_index in (0, 1) for m in metas))

    def test_chart_sheet_does_not_shift_following_tables(self):
        """首张 sheet 内嵌图表（LO 图表自带一张 internal table）：
        表↔sheet 的对应不能被它顶掉，第二张表仍对齐到第二张 sheet。"""
        chart_table = (
            '<table:table table:name="local-table">'
            "<table:table-column/>"
            "<table:table-row>" + cell("图表数据") + "</table:table-row>"
            "</table:table>"
        )
        fods = fods_doc(
            '<table:table table:name="S1">'
            "<table:table-column/>"
            "<table:table-row>" + cell("A1") + "</table:table-row>"
            "<table:table-row><table:table-cell><draw:frame><chart:chart>"
            + chart_table
            + "</chart:chart></draw:frame></table:table-cell></table:table-row>"
            "<table:table-row>" + cell("A3") + "</table:table-row>"
            "</table:table>"
            '<table:table table:name="S2">'
            "<table:table-column/>"
            "<table:table-row>" + cell("B1") + "</table:table-row>"
            "</table:table>")
        html = """<html><body>
<table cellspacing="0"><colgroup width="64"></colgroup>
<tr><td>A1</td></tr><tr><td><br></td></tr><tr><td>A3</td></tr></table>
<table cellspacing="0"><colgroup width="64"></colgroup>
<tr><td>B1</td></tr></table>
</body></html>"""
        with tempfile.TemporaryDirectory() as directory:
            metas = build_sheet_meta(
                scan_html_tables(write(directory, "a.html", html)),
                parse_fods(write(directory, "a.fods", fods)),
            )
        self.assertEqual(len(metas), 2)
        self.assertEqual(metas[0].rows, [(1, 3)])
        self.assertEqual(metas[0].sheet_index, 0)
        self.assertTrue(metas[0].verified)
        self.assertEqual(metas[1].rows, [(1, 1)])
        self.assertEqual(metas[1].sheet_index, 1)
        self.assertTrue(metas[1].verified)

    def test_format_pulled_origin_above_content(self):
        """只有 D1 有可见格式、内容在 A5：LO 从 A1 导出（格式拉高起点），
        对齐算法按内容反推，行号仍是 1-5。"""
        fods = fods_doc(
            '<table:table table:name="S">'
            "<table:table-column/>"
            "<table:table-row>"
            '<table:table-cell table:number-columns-repeated="3"/>'
            '<table:table-cell table:style-name="ceY"/>'
            "</table:table-row>"
            '<table:table-row table:number-rows-repeated="3">'
            '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
            "<table:table-row>" + cell("v") + "</table:table-row></table:table>")
        html = """<html><body><table>
<colgroup width="64"></colgroup><colgroup width="64"></colgroup>
<colgroup width="64"></colgroup><colgroup width="64"></colgroup>
<tr><td><br></td><td><br></td><td><br></td><td><br></td></tr>
<tr><td><br></td><td><br></td><td><br></td><td><br></td></tr>
<tr><td><br></td><td><br></td><td><br></td><td><br></td></tr>
<tr><td><br></td><td><br></td><td><br></td><td><br></td></tr>
<tr><td>v</td><td><br></td><td><br></td><td><br></td></tr>
</table></body></html>"""
        with tempfile.TemporaryDirectory() as directory:
            metas = build_sheet_meta(
                scan_html_tables(write(directory, "a.html", html)),
                parse_fods(write(directory, "a.fods", fods)),
            )
        self.assertEqual(metas[0].rows, [(1, 5)])
        self.assertEqual(metas[0].cols, [(0, 4)])
        self.assertTrue(metas[0].verified)

    def test_text_mismatch_falls_back_to_content_min(self):
        """HTML 文本与 FODS 对不上（如数字格式化差异）→ 用内容最小坐标，不标 verified。"""
        fods = fods_doc(
            '<table:table table:name="S">'
            "<table:table-column/>"
            "<table:table-row>" + cell("45") + "</table:table-row></table:table>")
        html = '<html><body><table><colgroup width="64"></colgroup><tr><td>45.00</td></tr></table></body></html>'
        with tempfile.TemporaryDirectory() as directory:
            metas = build_sheet_meta(
                scan_html_tables(write(directory, "a.html", html)),
                parse_fods(write(directory, "a.fods", fods)),
            )
        self.assertIsNotNone(metas[0])
        self.assertFalse(metas[0].verified)
        self.assertEqual(metas[0].rows, [(1, 1)])
        self.assertEqual(metas[0].cols, [(0, 1)])

    def test_no_colgroup_is_none(self):
        fods = fods_doc(
            '<table:table table:name="S">'
            "<table:table-column/>"
            "<table:table-row>" + cell("v") + "</table:table-row></table:table>")
        html = "<html><body><table><tr><td>v</td></tr></table></body></html>"
        with tempfile.TemporaryDirectory() as directory:
            metas = build_sheet_meta(
                scan_html_tables(write(directory, "a.html", html)),
                parse_fods(write(directory, "a.fods", fods)),
            )
        self.assertEqual(metas, [None])

    def test_more_tables_than_sheets_trailing_none(self):
        fods = fods_doc(
            '<table:table table:name="S">'
            "<table:table-column/>"
            "<table:table-row>" + cell("v") + "</table:table-row></table:table>")
        html = (
            '<html><body><table><colgroup width="64"></colgroup><tr><td>v</td></tr></table>'
            "<table><colgroup width='64'></colgroup><tr><td>w</td></tr></table></body></html>"
        )
        with tempfile.TemporaryDirectory() as directory:
            metas = build_sheet_meta(
                scan_html_tables(write(directory, "a.html", html)),
                parse_fods(write(directory, "a.fods", fods)),
            )
        self.assertIsNotNone(metas[0])
        self.assertTrue(metas[0].verified)
        self.assertIsNone(metas[1])

    def test_hidden_middle_sheet_is_skipped(self):
        fods = fods_doc(
            '<table:table table:name="A" table:style-name="taH">'
            "<table:table-column/><table:table-row>" + cell("secret") + "</table:table-row></table:table>"
            '<table:table table:name="B">'
            "<table:table-column/>"
            '<table:table-row table:number-rows-repeated="2">'
            '<table:table-cell table:number-columns-repeated="16384"/></table:table-row>'
            "<table:table-row>" + cell("real") + "</table:table-row></table:table>",
            auto_styles=(
                '<style:style style:name="taH" style:family="table">'
                '<style:table-properties table:display="false"/></style:style>'))
        html = '<html><body><table><colgroup width="64"></colgroup><tr><td><br></td></tr><tr><td>real</td></tr></table></body></html>'
        with tempfile.TemporaryDirectory() as directory:
            metas = build_sheet_meta(
                scan_html_tables(write(directory, "a.html", html)),
                parse_fods(write(directory, "a.fods", fods)),
            )
        self.assertEqual(metas[0].sheet_index, 1)  # 隐藏 sheet 0 被跳过
        self.assertEqual(metas[0].rows, [(2, 2)])  # tr0 空 ↔ 行 2，tr1 "real" ↔ 行 3
        self.assertTrue(metas[0].verified)


class SheetInfoEdgeTest(unittest.TestCase):
    def _sheet_with_hidden(self, hidden_rows, hidden_cols):
        sheet = SheetInfo(name="s")
        sheet.hidden_rows = list(hidden_rows)
        sheet.hidden_cols = list(hidden_cols)
        sheet.finalize()
        return sheet

    def test_visible_runs_start_inside_hidden_range(self):
        sheet = self._sheet_with_hidden([(1, 2), (5, 5)], [])
        # 起点落在隐藏段内 → 顺延到段后；跨段自动断开（输出为 1 基行号）
        self.assertEqual(sheet.visible_rows(0, 5), [(1, 1), (4, 2), (11, 2)])
        self.assertEqual(sheet.visible_rows(1, 3), [(4, 2), (11, 1)])

    def test_shift_edges(self):
        sheet = self._sheet_with_hidden([(0, 2), (4, 1)], [(1, 1)])
        self.assertIsNone(sheet.shift_up(2, 1))       # 行 0-1 都隐藏，上方无可见行
        self.assertIsNone(sheet.shift_up(2, 3))
        self.assertEqual(sheet.shift_up(5, 1), 3)     # 跳过隐藏行 4
        self.assertEqual(sheet.shift_up(9, 3), 6)     # 8、7、6 连续可见
        self.assertIsNone(sheet.shift_left(0, 1))
        self.assertEqual(sheet.shift_left(2, 1), 0)   # 跳过隐藏列 1

    def test_content_min_origin_skips_leading_hidden(self):
        sheet = self._sheet_with_hidden([(0, 3)], [])
        sheet.min_row = 1  # 内容在隐藏段内
        sheet.min_col = 0
        self.assertEqual(sheet.content_min_origin(), (3, 0))

    def test_merge_runs_adjacent_and_overlap(self):
        sheet = SheetInfo(name="s")
        sheet.hidden_rows = [(3, 2), (0, 2), (2, 1), (5, 1)]
        sheet.finalize()
        self.assertEqual(sheet.hidden_rows, [(0, 6)])  # 相邻 + 重叠合并


class SheetMetaJsonTest(unittest.TestCase):
    def test_json_shape_and_script_safety(self):
        from domain.sheet_grid import TableMeta

        data = sheet_meta_json([
            TableMeta(sheet_index=0, rows=[(4, 4)], cols=[(0, 1), (2, 2)], extra=0, verified=True),
            None,
        ])
        self.assertEqual(
            data,
            '{"v":1,"tables":[{"rows":[[4,4]],"cols":[[0,1],[2,2]],"extra":0},null]}',
        )
        self.assertNotIn("</script", data.lower())


if __name__ == "__main__":
    unittest.main()
