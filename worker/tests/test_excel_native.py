"""excel_native 测试：手写 xlsx zip 夹具 + 真实样例（large.xlsx / sample.xls）。

不依赖 LibreOffice。xlsx 夹具用标准库 zipfile 手工拼 OOXML 部件
（workbook / rels / sharedStrings / styles / worksheets），结构对照真实 Excel 导出；
老 .xls 解析依赖 xlrd，未安装时该用例 skip。
渲染产物落 worker/tmp/excel_native/，供人工检查 HTML 效果。
"""
import zipfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests.excel_native import Workbook, excel_to_html, parse_workbook

TESTDATA = Path(__file__).parent / 'testdata'
OUT_DIR = Path(__file__).parent.parent / 'tmp' / 'excel_native'

# ---------------------------------------------------------------- 手写 xlsx 夹具

CT_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '</Types>')

ROOT_RELS_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" '
                 'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                 'Target="xl/workbook.xml"/>'
                 '</Relationships>')

WORKBOOK_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<workbookPr/>'
                '<sheets>'
                '<sheet name="Sheet1" sheetId="1" r:id="rId1"/>'
                '<sheet name="汇总" sheetId="2" r:id="rId2"/>'
                '</sheets></workbook>')

WB_RELS_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" '
               'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
               'Target="worksheets/sheet1.xml"/>'
               '<Relationship Id="rId2" '
               'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
               'Target="worksheets/sheet2.xml"/>'
               '</Relationships>')

SHARED_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="6" uniqueCount="6">'
              '<si><t>季度报表</t></si>'
              '<si><t>地区</t></si>'
              '<si><t>数量</t></si>'
              '<si><t>占比</t></si>'
              '<si><t>华南</t></si>'
              '<si><t>华东</t></si>'
              '</sst>')

# cellXfs：0 默认；1 标题（粗体红字 14 号居中）；2 表头（黄底细框）；
# 3 日期（内置 14 号）；4 百分比（内置 10 号 0.00%）
STYLES_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<fonts count="2">'
              '<font><sz val="11"/><color theme="1"/><name val="Calibri"/></font>'
              '<font><b/><sz val="14"/><color rgb="FFFF0000"/></font>'
              '</fonts>'
              '<fills count="3">'
              '<fill><patternFill patternType="none"/></fill>'
              '<fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FFFFFF00"/><bgColor indexed="64"/></patternFill></fill>'
              '</fills>'
              '<borders count="2">'
              '<border><left/><right/><top/><bottom/><diagonal/></border>'
              '<border><left style="thin"><color rgb="FF808080"/></left>'
              '<right style="thin"><color rgb="FF808080"/></right>'
              '<top style="thin"><color rgb="FF808080"/></top>'
              '<bottom style="thin"><color rgb="FF808080"/></bottom><diagonal/></border>'
              '</borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="5">'
              '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1">'
              '<alignment horizontal="center" vertical="center"/></xf>'
              '<xf numFmtId="0" fontId="0" fillId="2" borderId="1" xfId="0" applyFill="1" applyBorder="1"/>'
              '<xf numFmtId="14" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '</cellXfs></styleSheet>')

# Sheet1 的 worksheet XML 在 build_fixture 里拼（A1:C1 合并标题 + 表头 + 数据）；
# 注意 mergeCells 必须排在 sheetData 之后（OOXML 元素顺序有约束）
SHEET2_XML = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<dimension ref="A1:B2"/>'
              '<sheetData>'
              '<row r="1"><c r="A1" t="inlineStr"><is><t>合计</t></is></c></row>'
              '<row r="2"><c r="A2"><v>391.5</v></c></row>'
              '</sheetData></worksheet>')


def build_fixture(path: Path) -> None:
    """拼一个最小但结构真实的 xlsx：合并、共享字符串、样式、百分比、日期。"""
    # 2026-12-15 的 1900 体系日期序列（>59，自 1899-12-30 起算，跳过假闰日）
    serial = (datetime(2026, 12, 15) - datetime(1899, 12, 30)).days
    sheet1 = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<dimension ref="A1:C5"/>'
        '<cols><col min="1" max="1" width="14" customWidth="1"/>'
        '<col min="2" max="3" width="10" customWidth="1"/></cols>'
        '<sheetData>'
        '<row r="1"><c r="A1" s="1" t="s"><v>0</v></c></row>'
        '<row r="2"><c r="A2" s="2" t="s"><v>1</v></c>'
        '<c r="B2" s="2" t="s"><v>2</v></c>'
        '<c r="C2" s="2" t="s"><v>3</v></c></row>'
        f'<row r="3"><c r="A3" s="2" t="s"><v>4</v></c>'
        f'<c r="B3" s="2"><v>45</v></c>'
        f'<c r="C3" s="4"><v>0.0675</v></c></row>'
        f'<row r="4"><c r="A4" t="s"><v>5</v></c><c r="B4"><v>346.5</v></c></row>'
        f'<row r="5"><c r="A5" s="3"><v>{serial}</v></c></row>'
        '</sheetData>'
        '<mergeCells count="1"><mergeCell ref="A1:C1"/></mergeCells>'
        '</worksheet>')
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('[Content_Types].xml', CT_XML)
        zf.writestr('_rels/.rels', ROOT_RELS_XML)
        zf.writestr('xl/workbook.xml', WORKBOOK_XML)
        zf.writestr('xl/_rels/workbook.xml.rels', WB_RELS_XML)
        zf.writestr('xl/sharedStrings.xml', SHARED_XML)
        zf.writestr('xl/styles.xml', STYLES_XML)
        zf.writestr('xl/worksheets/sheet1.xml', sheet1)
        zf.writestr('xl/worksheets/sheet2.xml', SHEET2_XML)


def write_out(name: str, html: str) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    path.write_text(html, encoding='utf-8')
    return path


class XlsxParserTest(unittest.TestCase):
    """手写夹具：断言解析模型与 HTML 渲染的关键点。"""

    @classmethod
    def setUpClass(cls):
        cls.fixture = TESTDATA / 'fixture_native.xlsx'
        build_fixture(cls.fixture)
        cls.wb = parse_workbook(cls.fixture)
        cls.html = excel_to_html(cls.fixture)

    def test_sheets(self):
        self.assertEqual([s.name for s in self.wb.sheets], ['Sheet1', '汇总'])

    def test_shared_string_and_style(self):
        """合并标题：共享字符串 + 粗体 + 居中 + 合并区域。"""
        sheet = self.wb.sheets[0]
        cell = sheet.cells[(0, 0)]
        self.assertEqual(cell.text, '季度报表')
        self.assertTrue(cell.style.bold)
        self.assertEqual(cell.style.font_color, '#FF0000')
        self.assertEqual(cell.style.align_h, 'center')
        self.assertEqual(sheet.merges, [(0, 0, 0, 2)])

    def test_header_fill_and_border(self):
        cell = self.wb.sheets[0].cells[(1, 0)]
        self.assertEqual(cell.text, '地区')
        self.assertEqual(cell.style.bg_color, '#FFFF00')
        self.assertEqual(cell.style.border_top, '1px solid #808080')

    def test_number_and_percent(self):
        sheet = self.wb.sheets[0]
        self.assertEqual(sheet.cells[(3, 1)].raw, 346.5)
        self.assertEqual(sheet.cells[(3, 1)].text, '346.5')  # General 整数去尾零
        self.assertEqual(sheet.cells[(2, 2)].text, '6.75%')  # 内置 10 号 0.00%

    def test_date(self):
        cell = self.wb.sheets[0].cells[(4, 0)]
        self.assertEqual(cell.raw, datetime(2026, 12, 15))
        self.assertEqual(cell.text, '2026-12-15')

    def test_col_widths(self):
        sheet = self.wb.sheets[0]
        self.assertEqual(sheet.col_widths[0], 14)
        self.assertEqual(sheet.col_widths[1], 10)

    def test_html(self):
        self.assertIn('colspan="3"', self.html)          # 合并标题
        self.assertIn('季度报表', self.html)
        self.assertIn('background-color:#FFFF00', self.html)
        self.assertIn('width:103px', self.html)          # 列宽 14*7+5
        self.assertIn('2026-12-15', self.html)
        # 被合并覆盖的 B1/C1 不输出 td
        sheet = self.wb.sheets[0]
        self.assertEqual(len(sheet.merges), 1)

    def test_sheet2_inline_str(self):
        sheet = self.wb.sheets[1]
        self.assertEqual(sheet.cells[(0, 0)].text, '合计')
        self.assertEqual(sheet.cells[(1, 0)].text, '391.5')

    @classmethod
    def tearDownClass(cls):
        write_out('fixture.html', cls.html)


class RealXlsxTest(unittest.TestCase):
    """真实压测样例 large.xlsx（200k 行 + 公式汇总表）。"""

    @classmethod
    def setUpClass(cls):
        cls.path = TESTDATA / 'large.xlsx'
        if not cls.path.exists():
            raise unittest.SkipTest('large.xlsx 不存在，先跑 generate_large_excel.py')
        cls.wb = parse_workbook(cls.path)
        cls.html = excel_to_html(cls.path)

    def test_sheets_and_rows(self):
        names = [s.name for s in self.wb.sheets]
        self.assertIn('测试数据', names)
        data = self.wb.sheets[0]
        self.assertGreater(data.nrows, 10000)

    def test_html_rendered(self):
        self.assertIn('<table>', self.html)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'html'):
            write_out('large.html', cls.html)


class RealXlsTest(unittest.TestCase):
    """真实老格式样例 sample.xls（OLE2/BIFF，含合并与百分比）。"""

    @classmethod
    def setUpClass(cls):
        try:
            import xlrd  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('xlrd 未安装，跳过老 .xls 用例')
        cls.path = TESTDATA / 'sample.xls'
        if not cls.path.exists():
            raise unittest.SkipTest('sample.xls 不存在')
        cls.wb = parse_workbook(cls.path)
        cls.html = excel_to_html(cls.path)

    def test_sheets(self):
        self.assertEqual([s.name for s in self.wb.sheets], ['Sheet1', 'Sheet2'])

    def test_title_and_merge(self):
        sheet = self.wb.sheets[0]
        cell = sheet.cells[(0, 0)]
        self.assertEqual(cell.text, '**公司客户分布情况')
        self.assertEqual(sheet.merges, [(0, 0, 0, 2)])

    def test_number_and_percent(self):
        sheet = self.wb.sheets[0]
        self.assertEqual(sheet.cells[(2, 1)].raw, 45)
        # 占比列带百分号（0.06756…按 0.00% 格式应为 6.76%）
        self.assertRegex(sheet.cells[(2, 2)].text, r'^6\.7\d%$')

    def test_html(self):
        self.assertIn('colspan="3"', self.html)
        self.assertIn('**公司客户分布情况', self.html)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'html'):
            write_out('sample.html', cls.html)
