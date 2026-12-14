#!/usr/bin/env python3
"""生成 20 万行数据的测试用 Excel（纯标准库实现，不依赖 openpyxl/xlsxwriter）。

产物：large-200k-rows.xlsx
  - Sheet「测试数据」：表头 + 200000 行数据，含日期/金额/百分比/文本/公式等各类型列
  - Sheet「汇总」：基于「测试数据」的统计公式（SUM/COUNT/AVERAGE/MAX/MIN/COUNTIF）

用法：python3 generate_large_excel.py [行数] [输出路径]
"""

import random
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path

# ---------------------------------------------------------------- 数据字典

SURNAMES = list("王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤")
GIVEN = ["伟", "芳", "娜", "秀英", "敏", "静", "丽", "强", "磊", "洋", "艳", "勇", "军", "杰", "娟", "涛", "明", "超", "秀兰", "霞", "平", "刚", "桂英", "建华", "文博", "雨欣", "志强", "海燕", "子涵", "浩然", "雅婷", "宇航", "思远", "晨曦", "嘉怡"]

DEPTS = ["技术研发部", "产品设计部", "市场营销部", "销售一部", "销售二部", "客户成功部", "供应链管理部", "财务管理部", "人力资源部", "法务合规部", "战略投资部", "数据中心运维部", "质量管理部", "采购中心", "行政后勤部"]
POSITIONS = ["初级工程师", "中级工程师", "高级工程师", "资深技术专家", "技术经理", "产品经理", "产品总监", "销售代表", "销售经理", "区域销售总监", "设计师", "视觉设计师", "运营专员", "运营经理", "财务专员", "会计主管", "HRBP", "人事专员", "法务专员", "采购专员", "项目经理", "数据分析师", "测试工程师", "运维工程师"]
CITIES = ["北京", "上海", "广州", "深圳", "杭州", "成都", "南京", "武汉", "西安", "苏州", "天津", "重庆", "长沙", "青岛", "郑州", "合肥", "福州", "厦门", "济南", "大连", "宁波", "无锡", "昆明", "贵阳"]
STATUSES = ["在职", "试用期", "待离职", "已离职", "外派驻场", "长期休假", "实习中"]
REMARK_TPL = [
    "负责{dept}的{kw}相关工作，本年度目标完成度{d}%。",
    "主导{kw}项目迭代，需求评审通过率{d}%，客户满意度评分{d}。",
    "参与跨部门{kw}专项，配合度良好，出差{d}天。",
    "承担{kw}模块的架构设计与性能优化，接口平均响应时间下降{d}%。",
    "负责{kw}流程标准化建设，输出规范文档{d}份。",
    "协助{kw}培训与新人带教，覆盖新员工{d}人。",
]
REMARK_KW = ["需求分析", "方案设计", "系统联调", "数据治理", "报表开发", "客户支持", "风险排查", "版本发布", "流程优化", "质量管控", "成本核算", "渠道拓展"]


def build_rows(total, stats=None):
    """生成 total 行数据，返回可迭代的 (row_xml, ...) 生成器。"""
    rnd = random.Random(20261214)
    base_date = date(2015, 1, 1)
    for i in range(1, total + 1):
        name = rnd.choice(SURNAMES) + rnd.choice(GIVEN)
        emp_no = "EMP%06d" % i
        dept = rnd.choice(DEPTS)
        position = rnd.choice(POSITIONS)
        city = rnd.choice(CITIES)
        if stats is not None:
            stats["depts"].add(dept)
            stats["cities"].add(city)
        hire = base_date + timedelta(days=rnd.randint(0, 3800))
        age = rnd.randint(22, 58)
        salary = round(rnd.uniform(8000, 120000), 2)
        rating = round(rnd.uniform(1.0, 5.0), 2)
        ratio = round(rnd.uniform(0.0, 1.0), 4)
        status = rnd.choice(STATUSES)
        remark = rnd.choice(REMARK_TPL).format(
            dept=dept, kw=rnd.choice(REMARK_KW), d=rnd.randint(5, 100)
        )
        # 日期转 Excel 序列号（1900 日期系统，1899-12-30 为原点）
        serial = (hire - date(1899, 12, 30)).days
        yield (
            i, name, emp_no, dept, position, city, serial, age,
            salary, rating, ratio, status, remark,
        )


# ---------------------------------------------------------------- XML 构造

def esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;"))


def col_letter(idx):
    """1 -> A, 27 -> AA"""
    s = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


HEADERS = [
    ("序号", 8, None), ("姓名", 12, None), ("工号", 14, None), ("部门", 16, None),
    ("职位", 18, None), ("城市", 10, None), ("入职日期", 14, 2), ("年龄", 8, 6),
    ("薪资(元)", 14, 3), ("绩效评分", 12, 5), ("销售占比", 12, 4), ("状态", 12, None),
    ("备注", 60, 7), ("行合计", 14, 5),
]
NCOL = len(HEADERS)
COLS = [col_letter(i + 1) for i in range(NCOL)]

# 样式索引（对应 styles.xml 中的 cellXfs 顺序）
S_HEADER, S_DATE, S_MONEY, S_PERCENT, S_DEC, S_INT, S_TEXT = 1, 2, 3, 4, 5, 6, 7


def cell(ref, style, value=None, is_text=False):
    if is_text:
        return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (
            ref, style, esc(value))
    if value is None:
        return '<c r="%s" s="%d"/>' % (ref, style)
    return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, style, value)


def header_row_xml():
    cells = []
    for i, (title, _, _) in enumerate(HEADERS):
        cells.append(cell("%s1" % COLS[i], S_HEADER, title, is_text=True))
    return '<row r="1" ht="22" customHeight="1">%s</row>' % "".join(cells)


def data_row_xml(rnum, row):
    idx, name, emp_no, dept, position, city, serial, age, salary, rating, ratio, status, remark = row
    c = []
    c.append(cell("%s%d" % (COLS[0], rnum), S_INT, idx))
    c.append(cell("%s%d" % (COLS[1], rnum), S_TEXT, name, is_text=True))
    c.append(cell("%s%d" % (COLS[2], rnum), S_TEXT, emp_no, is_text=True))
    c.append(cell("%s%d" % (COLS[3], rnum), S_TEXT, dept, is_text=True))
    c.append(cell("%s%d" % (COLS[4], rnum), S_TEXT, position, is_text=True))
    c.append(cell("%s%d" % (COLS[5], rnum), S_TEXT, city, is_text=True))
    c.append(cell("%s%d" % (COLS[6], rnum), S_DATE, serial))
    c.append(cell("%s%d" % (COLS[7], rnum), S_INT, age))
    c.append(cell("%s%d" % (COLS[8], rnum), S_MONEY, repr(salary)))
    c.append(cell("%s%d" % (COLS[9], rnum), S_DEC, repr(rating)))
    c.append(cell("%s%d" % (COLS[10], rnum), S_PERCENT, repr(ratio)))
    c.append(cell("%s%d" % (COLS[11], rnum), S_TEXT, status, is_text=True))
    c.append(cell("%s%d" % (COLS[12], rnum), S_TEXT, remark, is_text=True))
    # 行合计 = 薪资 + 绩效评分 + 销售占比
    c.append('<c r="%s%d" s="%d"><f>SUM(I%d:K%d)</f></c>' % (COLS[13], rnum, S_DEC, rnum, rnum))
    return '<row r="%d">%s</row>' % (rnum, "".join(c))


def sheet1_xml(total, stats):
    cols = "".join(
        '<col min="%d" max="%d" width="%d" customWidth="1"/>' % (i + 1, i + 1, w)
        for i, (_, w, _) in enumerate(HEADERS)
    )
    yield (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<dimension ref="A1:%s%d"/>'
        '<sheetViews><sheetView tabSelected="1" workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="15"/>'
        '<cols>%s</cols>'
        '<sheetData>'
        % (COLS[-1], total + 1, cols)
    )
    yield header_row_xml()
    for rnum, row in enumerate(build_rows(total, stats), start=2):
        yield data_row_xml(rnum, row)
    yield (
        '</sheetData>'
        '<autoFilter ref="A1:%s%d"/>'
        '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
        '</worksheet>' % (COLS[-1], total + 1)
    )


def sheet2_xml(total, stats):
    last = total + 1
    rows = [
        ("统计项", "数值", "说明", None),
        ("总行数", "COUNTA('测试数据'!A2:A%d)" % last, "数据区实际行数", 6),
        ("员工数（工号唯一）", "COUNTA('测试数据'!C2:C%d)" % last, "工号唯一性校验", 6),
        ("平均年龄", "AVERAGE('测试数据'!H2:H%d)" % last, "全员平均", 5),
        ("最大年龄", "MAX('测试数据'!H2:H%d)" % last, "", 6),
        ("最小年龄", "MIN('测试数据'!H2:H%d)" % last, "", 6),
        ("薪资合计", "SUM('测试数据'!I2:I%d)" % last, "元", 3),
        ("薪资平均值", "AVERAGE('测试数据'!I2:I%d)" % last, "元", 3),
        ("薪资最大值", "MAX('测试数据'!I2:I%d)" % last, "元", 3),
        ("绩效平均分", "AVERAGE('测试数据'!J2:J%d)" % last, "", 5),
        ("销售占比合计", "SUM('测试数据'!K2:K%d)" % last, "", 4),
        ("在职人数", "COUNTIF('测试数据'!L2:L%d,\"在职\")" % last, "", 6),
        ("试用期人数", "COUNTIF('测试数据'!L2:L%d,\"试用期\")" % last, "", 6),
        ("部门数", stats["dept"], "去重部门数（静态值，避免 O(n²) 公式）", 6),
        ("城市数", stats["city"], "去重城市数（静态值，避免 O(n²) 公式）", 6),
    ]
    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<dimension ref="A1:C%d"/>'
        '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        '<sheetFormatPr defaultRowHeight="15"/>'
        '<cols><col min="1" max="1" width="26" customWidth="1"/>'
        '<col min="2" max="2" width="22" customWidth="1"/>'
        '<col min="3" max="3" width="34" customWidth="1"/></cols>'
        '<sheetData>' % len(rows)
    ]
    for rnum, (a, b, c, style) in enumerate(rows, start=1):
        if rnum == 1:
            out.append(
                '<row r="1">%s%s%s</row>' % (
                    cell("A1", S_HEADER, a, is_text=True),
                    cell("B1", S_HEADER, b, is_text=True),
                    cell("C1", S_HEADER, c, is_text=True)))
            continue
        if isinstance(b, str) and (b.startswith("COUNTA") or b.startswith("SUMPRODUCT")
                                   or b.startswith("AVERAGE") or b.startswith("MAX")
                                   or b.startswith("MIN") or b.startswith("SUM(")
                                   or b.startswith("COUNTIF")):
            bcell = '<c r="B%d" s="%d"><f>%s</f></c>' % (rnum, style, b)
        else:
            bcell = cell("B%d" % rnum, style, b)
        out.append(
            '<row r="%d">%s%s%s</row>' % (
                rnum,
                cell("A%d" % rnum, S_TEXT, a, is_text=True),
                bcell,
                cell("C%d" % rnum, S_TEXT, c, is_text=True),
            ))
    out.append('</sheetData></worksheet>')
    return "".join(out)


# ---------------------------------------------------------------- 打包

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>"""

WORKBOOK = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets>
<sheet name="测试数据" sheetId="1" r:id="rId1"/>
<sheet name="汇总" sheetId="2" r:id="rId2"/>
</sheets>
<calcPr calcId="191029" fullCalcOnLoad="1"/>
</workbook>"""

WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/></numFmts>
<fonts count="2">
<font><sz val="11"/><name val="宋体"/><charset val="134"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="宋体"/><charset val="134"/></font>
</fonts>
<fills count="3">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF4472C4"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color rgb="FFD9D9D9"/></left><right style="thin"><color rgb="FFD9D9D9"/></right><top style="thin"><color rgb="FFD9D9D9"/></top><bottom style="thin"><color rgb="FFD9D9D9"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="8">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="2" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="常规" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""

CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<dc:title>魔法预览大文件压测数据</dc:title>
<dc:creator>magic-doc-view</dc:creator>
<cp:lastModifiedBy>magic-doc-view</cp:lastModifiedBy>
</cp:coreProperties>"""

APP = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
<Application>magic-doc-view testdata generator</Application>
</Properties>"""


def main():
    total = int(sys.argv[1]) if len(sys.argv) > 1 else 200000
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).with_name("large-200k-rows.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)

    stats = {"depts": set(), "cities": set()}

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("_rels/.rels", ROOT_RELS)
        zf.writestr("xl/workbook.xml", WORKBOOK)
        zf.writestr("xl/_rels/workbook.xml.rels", WORKBOOK_RELS)
        zf.writestr("xl/styles.xml", STYLES)
        zf.writestr("docProps/core.xml", CORE)
        zf.writestr("docProps/app.xml", APP)
        with zf.open("xl/worksheets/sheet1.xml", "w") as fh:
            for chunk in sheet1_xml(total, stats):
                fh.write(chunk.encode("utf-8"))
        summary = {"dept": len(stats["depts"]), "city": len(stats["cities"])}
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml(total, summary))

    print("生成完成: %s" % out)
    print("数据行数: %d (+1 表头)  文件大小: %.2f MB" % (total, out.stat().st_size / 1024 / 1024))


if __name__ == "__main__":
    main()
