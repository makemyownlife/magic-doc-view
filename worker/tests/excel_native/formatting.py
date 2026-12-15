"""数字格式 → 显示文本（xlsx 与 xls 两条解析路共用）。

Excel 数字格式码只实现预览需要的常用子集：日期时间、百分比、千分位、
General，其余按 General 展示。格式码解析用字符串特征判断，不做完整语法树。
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Optional

# 内置日期格式号（ECMA-376 §18.8.30）：14-22、27-36、45-47、50-58
DATE_FMT_IDS = set(range(14, 23)) | set(range(27, 37)) | set(range(45, 48)) | set(range(50, 59))

# 常用内置格式号 → 格式码（styles.xml 只记录自定义格式，内置号要查这张表）
BUILTIN_FMT_CODES = {
    2: '0.00', 3: '#,##0', 4: '#,##0.00', 9: '0%', 10: '0.00%',
    11: '0.00E+00', 37: '#,##0;(#,##0)', 40: '#,##0.00;(#,##0.00)',
}

# 格式码去掉引号字面量后出现这些字母即视为日期（数值占位符 0#?,. 不在此列）
_DATE_LETTER_RE = re.compile(r'[ymdhs]', re.IGNORECASE)
_QUOTED_RE = re.compile(r'"[^"]*"')


def resolve_fmt_code(fmt_id: Optional[int], fmt_code: Optional[str]) -> Optional[str]:
    """自定义码优先，其次查内置表。"""
    return fmt_code or BUILTIN_FMT_CODES.get(fmt_id or 0)


def is_date_fmt(fmt_id: Optional[int], fmt_code: Optional[str]) -> bool:
    if fmt_id is not None and fmt_id in DATE_FMT_IDS:
        return True
    if fmt_code:
        return bool(_DATE_LETTER_RE.search(_QUOTED_RE.sub('', fmt_code)))
    return False


def serial_to_datetime(serial: float, date1904: bool = False) -> datetime:
    """Excel 日期序列号 → datetime。

    1900 体系带著名的假闰日 bug：序列 60 是不存在的 1900-02-29，
    按 02-28 处理；序列 1~59 从 1899-12-31 起算，61 起从 1899-12-30 起算。
    """
    if date1904:
        return datetime(1904, 1, 1) + timedelta(days=serial)
    if serial < 60:
        return datetime(1899, 12, 31) + timedelta(days=serial)
    return datetime(1899, 12, 30) + timedelta(days=serial)


def _decimals_of(fmt_code: str) -> int:
    """格式码小数点后的 0/# 个数，如 '0.00%' → 2。"""
    tail = fmt_code.split('.', 1)
    if len(tail) < 2:
        return 0
    return len(re.findall(r'[0#?]', tail[1].split(';', 1)[0]))


def format_datetime(dt: datetime) -> str:
    """日期时间 → 显示文本；纯时间（序列小数部分）只展示时分秒。"""
    if (dt.hour, dt.minute, dt.second) == (0, 0, 0):
        return dt.strftime('%Y-%m-%d')
    if dt.date() in (date(1899, 12, 30), date(1899, 12, 31)):
        return dt.strftime('%H:%M:%S')
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def format_value(raw, fmt_id: Optional[int] = None,
                 fmt_code: Optional[str] = None, date1904: bool = False) -> str:
    """按格式号/格式码把原始值排版成显示文本。"""
    if isinstance(raw, bool):
        return 'TRUE' if raw else 'FALSE'
    if isinstance(raw, datetime):
        return format_datetime(raw)
    if not isinstance(raw, (int, float)):
        return str(raw)
    code = resolve_fmt_code(fmt_id, fmt_code)
    if is_date_fmt(fmt_id, code):
        return format_datetime(serial_to_datetime(raw, date1904))
    if code and '%' in code:
        return f'{raw * 100:.{_decimals_of(code)}f}%'
    if code and '#,##' in code:
        return f'{raw:,.{_decimals_of(code)}f}'
    if isinstance(raw, float):
        # General：Excel 最多展示 11 位有效数字
        return f'{raw:.11g}'
    return str(raw)
