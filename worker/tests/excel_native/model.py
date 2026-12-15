"""excel_native 数据模型：解析层产出、渲染层消费的中间表示。

只保留 HTML 预览能表达的信息（值、合并区域、常用样式、列宽），
不追求还原 Excel 全部格式能力（图表、条件格式、图片等不进模型）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class CellStyle:
    """单元格样式子集；None/False 表示未设置（渲染时落默认）。"""
    bold: bool = False
    italic: bool = False
    font_color: Optional[str] = None   # "#RRGGBB"
    bg_color: Optional[str] = None     # "#RRGGBB"
    align_h: Optional[str] = None      # left / center / right
    align_v: Optional[str] = None      # top / middle / bottom
    wrap: bool = False
    # 四边框为 CSS 片段（如 "1px solid #808080"），None 表示无边框
    border_top: Optional[str] = None
    border_bottom: Optional[str] = None
    border_left: Optional[str] = None
    border_right: Optional[str] = None


@dataclass
class Cell:
    text: str = ''                  # 已按数字格式排版好的显示文本
    raw: object = None              # 原始值（float/str/bool/datetime），调试与测试用
    style: CellStyle = field(default_factory=CellStyle)


@dataclass
class Sheet:
    name: str = ''
    nrows: int = 0                  # 实际使用范围（1 基，含合并区域撑开的格子）
    ncols: int = 0
    cells: Dict[Tuple[int, int], Cell] = field(default_factory=dict)  # {(0基行, 0基列): Cell}
    merges: List[Tuple[int, int, int, int]] = field(default_factory=list)  # [(r1, c1, r2, c2)] 闭区间
    col_widths: Dict[int, float] = field(default_factory=dict)  # {0基列: Excel 字符宽}


@dataclass
class Workbook:
    sheets: List[Sheet] = field(default_factory=list)
