"""LibreOffice 进程生命周期管理。

当前实现采用任务级独立进程，保留固定数量的 Office 转换槽位。它比共享一个
LibreOffice profile 更安全，并把进程启动、自检、超时和终止从业务流程中隔离。
未来若采用 UNO/unoserver 常驻池，只需实现相同的 ``convert`` 接口。
"""

from __future__ import annotations

import base64
import logging
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, NamedTuple, Optional

from config import OfficeConfig
from domain.errors import ConversionError
from domain.file_type import detect_type
from domain.sheet_grid import (
    TableMeta,
    build_sheet_meta,
    parse_fods,
    scan_html_tables,
    sheet_meta_json,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# HTML 产物校验与图片内联（仅 xls/xlsx → html 分支使用，PDF 路径不经过）
# LibreOffice Calc 的 HTML 导出固定输出 <html>…<table>…，内嵌图片以相对路径
# 写在与 HTML 同目录（即 task_dir），内联为 data URI 后产物才是单个自包含文件。
# ---------------------------------------------------------------------------

_BOM = b"\xef\xbb\xbf"
_IMAGE_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "svg": "image/svg+xml",
    "bmp": "image/bmp",
}
_SRC_RE = re.compile(rb'''src\s*=\s*(")([^"]+)("|')''', re.IGNORECASE)
_SRC_RE_STR = re.compile(r'''src\s*=\s*(")([^"]+)("|')''', re.IGNORECASE)


def validate_html_artifact(path: Path) -> None:
    """字节级校验 LibreOffice 的 HTML 产物：BOM 后以 < 开头且开头含 <table。"""
    data = path.read_bytes().lstrip(_BOM).lstrip()
    if not data.startswith(b"<") or b"<table" not in data[:65536].lower():
        raise ConversionError("LibreOffice 产物不是合法 HTML 表格文档")


# 注入到 LO 样式块之后的覆盖样式：LO Calc 导出默认 x-small 字号、无内边距、
# 无网格线、表格贴边，"Overview/Sheet N" 导航与 <hr> 突兀；本样式必须在
# LO 的 <style> 之后插入（同级选择器按顺序后者胜出）
_POLISH_CSS = """
body { background: #f2f3f5; margin: 0; }
table { background: #fff; border-collapse: collapse; margin: 20px auto; box-shadow: 0 1px 4px rgba(0,0,0,.1); }
td, th { border: 1px solid #e4e7ed; padding: 3px 8px; font-size: 13px; line-height: 1.6; color: #303133; font-family: -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif; }
/* 不给 td 强制背景：源文件的填充色（LO 以 bgcolor 属性写入）必须透出，
   无填充单元格由 table 的白底兜底 */
h1 { display: none; }
hr { display: none; }
.mdv-sheet-title { display: block; max-width: 960px; margin: 24px auto 8px; padding: 0 4px; font-size: 15px; font-weight: 600; color: #303133; }
/* tab 条已标明当前 sheet 名，区块标题冗余；仅多 sheet（JS 挂了退化纵向排列时仍显示） */
body.mdv-with-tabs .mdv-sheet-title { display: none; }
.mdv-nav { max-width: 960px; margin: 16px auto 0; text-align: center; }
.mdv-nav a { display: inline-block; margin: 3px; padding: 4px 14px; background: #fff; border: 1px solid #dcdfe6; border-radius: 14px; color: #409eff; text-decoration: none; font-size: 13px; }
.mdv-nav a:hover { background: #ecf5ff; }
.mdv-nav br { display: none; }
.mdv-tabs { position: fixed; left: 0; right: 0; bottom: 0; z-index: 10; display: flex; gap: 4px; overflow-x: auto; background: #fff; border-top: 1px solid #dcdfe6; padding: 6px 8px; box-shadow: 0 -1px 4px rgba(0,0,0,.06); }
.mdv-tabs button { flex: 0 0 auto; max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; border: 1px solid #dcdfe6; background: #f5f7fa; color: #606266; border-radius: 4px; padding: 4px 16px; font-size: 13px; cursor: pointer; font-family: inherit; }
.mdv-tabs button.active { background: #ecf5ff; border-color: #409eff; color: #409eff; }
body.mdv-with-tabs { padding-bottom: 48px; }
a { color: #409eff; }
comment { display: none; }
/* ---- 表格网格（WPS/Excel 风格）：页内 JS 挂上 mdv-grid 后接管；无 JS 时以上
   基础规则兜底（居中卡片）。mdv-fixed = 列宽严格按 LO 的 <colgroup width>
   （即 Excel 列宽），table-layout: fixed 下浏览器不再按内容拉宽列，长内容
   折行不裁剪 ---- */
table.mdv-grid { margin: 16px auto; }
table.mdv-grid.mdv-fixed { table-layout: fixed; width: auto; }
table.mdv-grid td { padding: 0 4px; line-height: 1.3; border: 1px solid #d4d7de; overflow-wrap: anywhere; word-break: break-word; }
table.mdv-grid th { background: #f3f4f6; color: #4b5057; font-size: 12px; font-weight: 400; text-align: center; padding: 0 4px; line-height: 1.3; border: 1px solid #c9cdd4; white-space: nowrap; user-select: none; -webkit-user-select: none; }
/* 列标行冻结在顶部、行号列冻结在左侧；层级：角格 > 列标 > 行号（mdv-tabs 固定条 z-10 互不遮挡） */
table.mdv-grid thead th { position: sticky; top: 0; z-index: 3; }
table.mdv-grid th.mdv-rowh { position: sticky; left: 0; z-index: 2; min-width: 40px; }
table.mdv-grid thead th.mdv-corner { left: 0; z-index: 4; }
/* JS 建完表头后给 body 挂 mdv-grid-on：网格贴左上角（Excel 式），不再居中卡片；
   仅保留 8px 呼吸边。单 sheet 的空导航块一并收掉，sheet 标题同步左对齐 */
body.mdv-grid-on { padding: 8px; }
body.mdv-grid-on.mdv-with-tabs { padding-bottom: 56px; }
body.mdv-grid-on table.mdv-grid { margin: 0; }
body.mdv-grid-on .mdv-sheet-title { max-width: none; margin: 4px 2px 8px; text-align: left; }
body.mdv-grid-on .mdv-nav { display: none; }
@media print {
  table.mdv-grid thead th, table.mdv-grid th.mdv-rowh { position: static; }
  table.mdv-grid { box-shadow: none; margin: 0; }
  body.mdv-grid-on { padding: 0; }
  .mdv-tabs { display: none; }
  body.mdv-with-tabs { padding-bottom: 0; }
}
"""

# 底部 sheet 切换条：加载时把每个 sheet 区块（锚点到下一锚点之间）包成 <section>，
# 默认只显示第一个，其余 display:none（不用 CSS 预隐藏——JS 挂了优雅退化为纵向排列）。
# 单 sheet 文件不注入此脚本，保持整页直出。
_TABS_JS = """
(function () {
  var anchors = document.querySelectorAll('a[name^="table"]');
  if (anchors.length < 2) return;
  var sections = [];
  for (var i = 0; i < anchors.length; i++) {
    var sec = document.createElement('section');
    sec.className = 'mdv-sheet';
    var a = anchors[i];
    a.parentNode.insertBefore(sec, a);
    var stop = anchors[i + 1] || null;
    var node = a;
    while (node && node !== stop) {
      var next = node.nextSibling;
      sec.appendChild(node);
      node = next;
    }
    sections.push(sec);
  }
  var btns = [];
  var bar = document.createElement('div');
  bar.className = 'mdv-tabs';
  function activate(idx) {
    for (var j = 0; j < sections.length; j++) {
      sections[j].style.display = j === idx ? '' : 'none';
      btns[j].className = j === idx ? 'active' : '';
    }
    window.scrollTo(0, 0);
  }
  for (var i = 0; i < sections.length; i++) {
    var em = sections[i].querySelector('h1 em');
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = (em && em.textContent) || ('Sheet' + (i + 1));
    btn.addEventListener('click', (function (idx) {
      return function () { activate(idx); };
    })(i));
    btns.push(btn);
    bar.appendChild(btn);
  }
  document.body.appendChild(bar);
  document.body.className += ' mdv-with-tabs';
  activate(0);
})();
"""

# 网格表头脚本：给每个 <table> 顶部建列标行（A、B、C…）、每行行首插行号（1、2、3…），
# 并按 rowspan/colspan 占位补齐空格、冻结列标行与行号列。行/列标注从
# #mdv-sheet-meta 的 JSON 读真实坐标（worker 端经 FODS 对齐），取不到或长度
# 不够时退化为顺序编号。注入于 </body> 前（tab 脚本之后），同步执行完毕才触发
# iframe load，不会闪出无表头状态。
_GRID_JS = """
(function () {
  function colName(idx) {
    var s = '';
    for (var i = idx; i >= 0; i = Math.floor(i / 26) - 1) s = String.fromCharCode(65 + (i % 26)) + s;
    return s;
  }
  function intAttr(el, name) { var v = parseInt(el.getAttribute(name), 10); return isNaN(v) ? 0 : v; }
  function expand(rle, len) {
    if (!rle || !rle.length) return null;
    var out = [];
    for (var i = 0; i < rle.length; i++)
      for (var k = 0; k < rle[i][1]; k++) out.push(rle[i][0] + k);
    while (out.length < len) out.push(out.length ? out[out.length - 1] + 1 : 1);
    return out;
  }

  var metas = [];
  var metaNode = document.getElementById('mdv-sheet-meta');
  if (metaNode) {
    try { metas = (JSON.parse(metaNode.textContent).tables) || []; } catch (e) { metas = []; }
  }

  var tables = document.querySelectorAll('table');
  var touched = false;
  for (var t = 0; t < tables.length; t++) {
    var table = tables[t];
    if (table.tHead || table.closest('td, th')) continue;  // 已处理 / 嵌套表

    // 1) 列宽：<colgroup span=W width=P>（LO 写法）或其内 <col> 子元素
    var widths = [];
    var groups = table.getElementsByTagName('colgroup');
    for (var g = 0; g < groups.length; g++) {
      var grp = groups[g], cols = grp.getElementsByTagName('col');
      if (cols.length) {
        for (var c = 0; c < cols.length; c++) widths.push(intAttr(cols[c], 'width'));
      } else {
        var w = intAttr(grp, 'width'), span = Math.max(1, intAttr(grp, 'span'));
        for (var n = 0; n < span; n++) widths.push(w);
      }
    }

    // 2) 占位：算每个既有格子的起始列；cover[j] = 列 j 被上方 rowspan 覆盖到哪一行（不含）
    var rows = [];
    for (var b = 0; b < table.tBodies.length; b++)
      for (var r = 0; r < table.tBodies[b].rows.length; r++) rows.push(table.tBodies[b].rows[r]);
    if (!rows.length) continue;
    var cover = [], place = [], C = widths.length;
    for (r = 0; r < rows.length; r++) {
      var cells = rows[r].cells, j = 0, list = [];
      for (var i = 0; i < cells.length; i++) {
        var cs = Math.max(1, cells[i].colSpan), rs = Math.max(1, cells[i].rowSpan);
        while (j < cover.length && cover[j] > r) j++;
        for (var k = 0; k < cs; k++) cover[j + k] = Math.max(cover[j + k] || 0, r + rs);
        list.push({ cell: cells[i], col: j });
        j += cs;
      }
      place.push(list);
      if (j > C) C = j;
    }
    var extra = 0, meta = metas[t] || null;
    if (meta && meta.extra > 0) extra = meta.extra;  // rowspan 越过末行的幽灵行数

    // 3) 行/列标注：有元数据用真实坐标，否则顺序编号
    var rowLabels = meta ? expand(meta.rows, rows.length + extra) : null;
    if (!rowLabels) { rowLabels = []; for (r = 0; r < rows.length + extra; r++) rowLabels.push(r + 1); }
    var colLabels = meta ? expand(meta.cols, C) : null;
    if (!colLabels) { colLabels = []; for (j = 0; j < C; j++) colLabels.push(j); }

    // 4) 列定义补齐：行号列插最前（否则 LO 的 colgroup 整体错位一格）；
    //    越出 colgroup 的列按末列宽补尾
    var anchor = table.firstChild;
    while (anchor && anchor.tagName === 'COLGROUP') anchor = anchor.nextSibling;
    var lastLen = String(rowLabels[rowLabels.length - 1]).length;
    var rhCol = document.createElement('colgroup');
    rhCol.setAttribute('span', '1');
    rhCol.setAttribute('width', String(Math.min(80, Math.max(32, lastLen * 8 + 16))));
    table.insertBefore(rhCol, table.firstChild);
    if (C > widths.length && widths.length) {
      var tail = document.createElement('colgroup');
      tail.setAttribute('span', String(C - widths.length));
      tail.setAttribute('width', String(widths[widths.length - 1]));
      table.insertBefore(tail, anchor);
    }

    // 5) 表头：角格 + 每列字母（真实列坐标 → A..Z, AA..）
    var thead = document.createElement('thead'), hr = document.createElement('tr');
    var corner = document.createElement('th');
    corner.className = 'mdv-corner';
    hr.appendChild(corner);
    for (j = 0; j < C; j++) {
      var th = document.createElement('th');
      th.scope = 'col';
      th.textContent = colName(colLabels[j]);
      hr.appendChild(th);
    }
    thead.appendChild(hr);
    table.insertBefore(thead, anchor);

    // 6) 逐行：行首插行号 th；缺格补空 td（被上方 rowspan 覆盖的列不放）
    var tbody = table.tBodies[table.tBodies.length - 1] || table.createTBody();
    for (r = 0; r < rows.length + extra; r++) {
      var tr = r < rows.length ? rows[r] : tbody.insertRow(-1);
      var list = r < rows.length ? place[r] : [];
      var at = {}, complete = list.length === C;
      for (i = 0; i < list.length; i++) {
        at[list[i].col] = list[i].cell;
        if (list[i].col !== i) complete = false;
      }
      var thR = document.createElement('th');
      thR.className = 'mdv-rowh';
      thR.scope = 'row';
      thR.textContent = rowLabels[r];
      if (complete) { tr.insertBefore(thR, tr.firstChild); continue; }
      var frag = document.createDocumentFragment();
      frag.appendChild(thR);
      for (j = 0; j < C; j++) {
        if (at[j]) frag.appendChild(at[j]);
        else if (cover[j] > r) continue;
        else {
          var td = document.createElement('td');
          td.innerHTML = '<br>';  // 与 LO 空格一致，撑起行高
          frag.appendChild(td);
        }
      }
      while (tr.firstChild) tr.removeChild(tr.firstChild);
      tr.appendChild(frag);
    }

    // 7) 列宽齐全且都 >0 才固定布局（列宽严格 = Excel 列宽；缺失则保持自适应）
    table.className += ' mdv-grid';
    var fixed = widths.length > 0;
    for (i = 0; i < widths.length; i++) if (!(widths[i] > 0)) fixed = false;
    if (fixed) table.className += ' mdv-fixed';
    touched = true;
  }
  // 网格生效才切换到贴角布局（CSS 侧 body.mdv-grid-on），无表格时保持居中卡片
  if (touched) document.body.className += ' mdv-grid-on';
})();
"""

_SHEET_H1_RE = re.compile(r"<h1>\s*Sheet\s", re.IGNORECASE)
_OVERVIEW_RE = re.compile(r"<h1>\s*Overview\s*</h1>", re.IGNORECASE)
# 注意：class 挂在 <center> 上而非外层 <p>——<center> 是块级元素，浏览器解析时
# 会把 <p> 自动提前闭合，<a> 实际是 <p> 的兄弟节点，挂 <p> 上选择器匹配不到
_NAV_OPEN_RE = re.compile(r"<p>\s*<center>", re.IGNORECASE)
_NAV_CLOSE_RE = re.compile(r"</center>\s*</p>", re.IGNORECASE)
# 多 sheet 时顶部锚点导航被底部 tab 条取代，整块移除
_NAV_BLOCK_RE = re.compile(r"<p>\s*<center>.*?</center>\s*</p>", re.IGNORECASE | re.DOTALL)
_SHEET_ANCHOR_RE = re.compile(r'<a\s+name="table\d+"', re.IGNORECASE)


def polish_html_artifact(html_path: Path, sheet_meta: Optional[List[Optional[TableMeta]]] = None) -> None:
    """给 LibreOffice 的 HTML 产物注入预览样式与网格表头（行号/列标）。

    ``sheet_meta`` 为各表的行列标注（None 表 = 顺序编号），有值时注入 JSON 供
    页内 JS 使用。只做确定性的文本变换（LO Calc 导出结构固定）；失败不应影响
    产物本身，故吞异常。
    """
    try:
        html = html_path.read_text(encoding="utf-8", errors="replace")
        html = _OVERVIEW_RE.sub("", html)
        html = _SHEET_H1_RE.sub('<h1 class="mdv-sheet-title">Sheet ', html)
        sheet_count = len(_SHEET_ANCHOR_RE.findall(html))
        if sheet_count >= 2:
            # 多 sheet：顶部锚点导航被底部 tab 条取代，整块移除
            html = _NAV_BLOCK_RE.sub("", html, count=1)
        else:
            html = _NAV_OPEN_RE.sub('<center class="mdv-nav">', html, count=1)
            html = _NAV_CLOSE_RE.sub("</center>", html, count=1)
        html = html.replace(
            "</head>",
            f"<style>{_POLISH_CSS}</style>"
            '<meta name="viewport" content="width=device-width, initial-scale=1"></head>',
            1,
        )
        # 注入顺序即执行顺序：tab 包裹区块 → 元数据 → 建表头
        if sheet_count >= 2:
            html = html.replace("</body>", f"<script>{_TABS_JS}</script></body>", 1)
        if sheet_meta is not None:
            html = html.replace(
                "</body>",
                '<script type="application/json" id="mdv-sheet-meta">'
                + sheet_meta_json(sheet_meta)
                + "</script></body>",
                1,
            )
        html = html.replace("</body>", f"<script>{_GRID_JS}</script></body>", 1)
        html_path.write_text(html, encoding="utf-8")
    except Exception:  # noqa: BLE001 — 美化失败不阻断交付
        logger.warning("HTML 产物样式注入失败（保留原始产物）", exc_info=True)


def inline_html_sidecar_images(html_path: Path, sidecar_dir: Path) -> int:
    """把 HTML 中指向 sidecar_dir 的相对图片引用内联为 base64 data URI。

    字节级操作保持原编码；外链 http(s)/data/file 引用与缺失的 sidecar 原样保留
    （坏图好过坏 HTML）。返回内联数量。
    """
    data = html_path.read_bytes()
    base_dir = sidecar_dir.resolve()
    inlined = 0

    def repl(match: "re.Match[bytes]") -> bytes:
        nonlocal inlined
        quote, ref = match.group(1), match.group(2)
        low = ref.lower()
        if low.startswith((b"http://", b"https://", b"data:", b"file:")):
            return match.group(0)
        ext = low.rsplit(b".", 1)[-1].decode("ascii", "replace")
        mime = _IMAGE_MIME.get(ext)
        if not mime:
            return match.group(0)
        candidate = (sidecar_dir / ref.decode("utf-8", "replace")).resolve()
        if not candidate.is_relative_to(base_dir) or not candidate.is_file():
            return match.group(0)
        b64 = base64.b64encode(candidate.read_bytes())
        inlined += 1
        return b"src=" + quote + b"data:" + mime.encode() + b";base64," + b64 + match.group(3)

    new_data = _SRC_RE.sub(repl, data)
    if inlined:
        html_path.write_bytes(new_data)
    return inlined


def link_html_sidecar_assets(
    html_path: Path, sidecar_dir: Path, output_dir: Path, base_url: str, key: str, task_id: str
) -> int:
    """把 HTML 的相对图片引用改为静态文件外链，sidecar 移入 output_dir/assets/{key}/。

    引用重写为 ``{base_url}/{key}/imgN.{ext}``（按首次出现顺序编号，确定性命名：
    同一源文件的多次转码产物引用一致，且 URL 不泄露 task_id）；同一引用多处出现
    只移动一次。外链 http(s)/data/file 引用与缺失的 sidecar 原样保留。返回外链数量。

    并发安全：同 key 并发转码时图片内容相同，sidecar 先按 task_id 暂存再原子改名，
    不会读到半截文件。
    """
    data = html_path.read_text(encoding="utf-8", errors="replace")
    base_dir = sidecar_dir.resolve()
    assets_dir = (output_dir / "assets" / key).resolve()
    assets_dir.mkdir(parents=True, exist_ok=True)
    renamed: dict[str, str] = {}
    linked = 0

    def repl(match: "re.Match[str]") -> str:
        nonlocal linked
        quote, ref = match.group(1), match.group(2)
        low = ref.lower()
        if low.startswith(("http://", "https://", "data:", "file:", "/")):
            return match.group(0)
        ext = low.rsplit(".", 1)[-1]
        if ext not in _IMAGE_MIME:
            return match.group(0)
        candidate = (sidecar_dir / ref).resolve()
        if not candidate.is_relative_to(base_dir) or not candidate.is_file():
            return match.group(0)
        if ref not in renamed:
            linked += 1
            renamed[ref] = f"img{linked}.{ext}"
            staged = assets_dir / f".{task_id}.{renamed[ref]}.tmp"
            shutil.copyfile(candidate, staged)
            os.replace(staged, assets_dir / renamed[ref])
        return f"src={quote}{base_url}/{key}/{renamed[ref]}{quote}"

    new_data = _SRC_RE_STR.sub(repl, data)
    if linked:
        html_path.write_text(new_data, encoding="utf-8")
    return linked


class _SofficeRun(NamedTuple):
    """一趟 soffice 的结果：退出码与输出尾部，成败由调用方判定。"""

    returncode: int
    stdout_tail: str
    stderr_tail: str

    def describe(self) -> str:
        return f"stdout={self.stdout_tail!r}; stderr={self.stderr_tail!r}"


class OfficeComponent(ABC):
    """Office 转换组件接口。

    业务层只依赖此接口。任务级 soffice、UNO 常驻池或远程转换服务都可以作为
    后端实现；生命周期必须由 WorkerApplication 统一管理。
    """

    @abstractmethod
    def start(self) -> None:
        """启动并完成可用性自检。"""

    @abstractmethod
    def stop(self) -> None:
        """停止领取转换并释放所有进程。"""

    @abstractmethod
    def convert(
        self,
        source_path: Path,
        task_dir: Path,
        output_dir: Path,
        task_id: str,
        file_ext: str,
        output_name: str = "",
        *,
        target_format: str = "pdf",
        assets_base_url: str = "",
    ) -> Path:
        """把 Office 文档转换为最终产物（PDF 或 HTML）。

        ``output_name`` 为最终文件名（如 ``{url_sha256}.pdf``），缺省按 task_id 命名；
        LibreOffice 中间产物与暂存文件仍按 task_id 命名，与 output_name 无关。
        ``target_format`` 为 ``pdf``（默认）或 ``html``（xls/xlsx 分支）。
        ``assets_base_url`` 非空时 HTML 图片以静态文件外链，否则内联为 data URI。
        """


class LibreOfficeComponent(OfficeComponent):
    """任务级独立 soffice 后端。

    ``pool_size`` 限制同时运行的 soffice 数量，但不会预启动常驻实例。每个任务
    都有独立进程、profile 与临时目录，完成后进程自然退出。
    表格转 HTML 额外跑一趟 fods 提取行列结构（:_collect_sheet_meta），两趟共用
    ``task_timeout_secs`` 一份预算。
    """

    # 第二趟（fods）的最小剩余预算：低于它宁可顺序编号也不冒险（LO 冷启动秒级）
    _METADATA_MIN_SECS = 15
    # fods 会把内嵌图片写成 base64，超过此大小直接放弃对齐（流式解析内存仍有界）
    _FODS_MAX_BYTES = 256 * 1024 * 1024

    def __init__(self, config: OfficeConfig):
        self._config = config
        self._slots = threading.BoundedSemaphore(config.pool_size)
        self._executable = config.executable
        self._running = False
        self._processes: set[subprocess.Popen] = set()
        self._process_lock = threading.Lock()

    def start(self) -> None:
        executable = shutil.which(self._config.executable)
        if executable is None:
            if self._config.validate_on_start:
                raise RuntimeError(f"找不到 LibreOffice 命令: {self._config.executable}")
            logger.warning("未找到 LibreOffice 命令，Office 任务将在转换时失败")
        else:
            self._executable = executable
            if self._config.validate_on_start:
                result = subprocess.run(
                    [self._executable, "--headless", "--version"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=self._config.startup_timeout_secs,
                    check=False,
                )
                if result.returncode != 0:
                    raise RuntimeError(
                        "LibreOffice 启动自检失败: "
                        + (result.stderr or result.stdout).decode(errors="replace")[-500:]
                    )
                version = (result.stdout or result.stderr).decode(errors="replace").strip()
                logger.info("LibreOffice 就绪: %s, slots=%d", version, self._config.pool_size)
        self._running = True

    def stop(self) -> None:
        self._running = False
        with self._process_lock:
            processes = list(self._processes)
        for process in processes:
            self._terminate_process_group(process)
        logger.info("LibreOfficeComponent 已停止")

    def convert(
        self,
        source_path: Path,
        task_dir: Path,
        output_dir: Path,
        task_id: str,
        file_ext: str,
        output_name: str = "",
        *,
        target_format: str = "pdf",
        assets_base_url: str = "",
    ) -> Path:
        if not self._running:
            raise ConversionError("LibreOfficeComponent 未启动")

        # 排队等待槽位有上限：无限等待会让任务在"已回写 transcoding 但实际在排队"
        # 的状态下挂死，停止时也无法及时退出（stop_event 对阻塞在 acquire 的线程无效）
        timeout = self._config.queue_timeout_secs
        if not self._slots.acquire(timeout=timeout):
            raise ConversionError(
                f"转换排队超时（{timeout}s）：并发槽已满（pool_size={self._config.pool_size}）"
            )
        try:
            return self._convert_with_slot(
                source_path.resolve(),
                task_dir.resolve(),
                output_dir.resolve(),
                task_id,
                file_ext,
                output_name,
                target_format,
                assets_base_url,
            )
        finally:
            self._slots.release()

    def _convert_with_slot(
        self,
        source_path: Path,
        task_dir: Path,
        output_dir: Path,
        task_id: str,
        file_ext: str,
        output_name: str = "",
        target_format: str = "pdf",
        assets_base_url: str = "",
    ) -> Path:
        named_source = task_dir / f"{task_id}.{file_ext}"
        if source_path != named_source:
            shutil.copyfile(source_path, named_source)

        profile_dir = (task_dir / "lo_profile").resolve()
        profile_dir.mkdir(parents=True, exist_ok=True)
        temp_dir = (task_dir / "lo_tmp").resolve()
        temp_dir.mkdir(parents=True, exist_ok=True)

        env = os.environ.copy()
        env["HOME"] = str(task_dir)
        env["TMPDIR"] = str(temp_dir)

        # 一个任务一份总超时预算：html 与（表格分支的）fods 两趟共用，第二趟只拿
        # 剩余时间——最坏墙钟时间不变，compose 的 stop_grace_period 预算依然成立
        deadline = time.monotonic() + self._config.task_timeout_secs
        run = self._run_soffice(
            self.build_command(named_source, task_dir, profile_dir, target_format),
            env,
            self._config.task_timeout_secs,
        )
        if run.returncode != 0:
            raise ConversionError(f"LibreOffice 退出码 {run.returncode}; {run.describe()}")

        produced = task_dir / f"{task_id}.{target_format}"
        if not produced.is_file():
            raise ConversionError(f"LibreOffice 未生成 {target_format.upper()}; {run.describe()}")
        if target_format == "html":
            validate_html_artifact(produced)
            # 元数据采集要在图片内联/外链之前：此时 HTML 还没有 base64，扫描最省
            sheet_meta = self._collect_sheet_meta(
                named_source, task_dir, profile_dir, env, task_id, produced, deadline
            )
            # 最终产物键（sha 或 task_id）先于后处理确定：外链模式需要它拼资产 URL
            artifact_key = Path(output_name or f"{task_id}.{target_format}").stem
            if assets_base_url:
                linked = link_html_sidecar_assets(
                    produced,
                    sidecar_dir=task_dir,
                    output_dir=output_dir,
                    base_url=assets_base_url,
                    key=artifact_key,
                    task_id=task_id,
                )
                logger.info("HTML 产物外链图片 %d 张: task_id=%s key=%s", linked, task_id, artifact_key)
            else:
                inlined = inline_html_sidecar_images(produced, sidecar_dir=task_dir)
                if inlined:
                    logger.info("HTML 产物内联图片 %d 张: task_id=%s", inlined, task_id)
            polish_html_artifact(produced, sheet_meta=sheet_meta)
        else:
            if detect_type(str(produced)) != "pdf":
                raise ConversionError("LibreOffice 产物不是合法 PDF")

        output_dir.mkdir(parents=True, exist_ok=True)
        # 最终产物按 output_name 命名（缺省 task_id；gateway 传 URL hash 以复用产物），
        # 暂存文件仍按 task_id，两个同 URL 任务并发时不会共用同一个暂存文件
        final_path = output_dir / (output_name or f"{task_id}.{target_format}")
        staged_path = output_dir / f".{task_id}.{target_format}.tmp"
        try:
            shutil.move(str(produced), str(staged_path))
            os.replace(staged_path, final_path)
        finally:
            staged_path.unlink(missing_ok=True)
        return final_path

    def _collect_sheet_meta(
        self,
        source: Path,
        task_dir: Path,
        profile_dir: Path,
        env: dict,
        task_id: str,
        produced_html: Path,
        deadline: float,
    ) -> Optional[List[Optional[TableMeta]]]:
        """第二趟 ``soffice --convert-to fods``（同一 profile，启动更快）取 sheet
        结构，与 HTML 的 <table> 按内容对齐得到行号/列标元数据。

        元数据是锦上添花：任何失败（预算不足、转换失败、解析/对齐异常、组件已
        停止）只告警并返回 None，HTML 照常交付（页内 JS 退化为顺序编号）。
        """
        try:
            remaining = deadline - time.monotonic()
            if remaining < self._METADATA_MIN_SECS:
                logger.info(
                    "剩余预算 %.1fs 不足 %ds，跳过 sheet 元数据: task_id=%s",
                    remaining, self._METADATA_MIN_SECS, task_id,
                )
                return None
            fods = task_dir / f"{task_id}.fods"
            run = self._run_soffice(
                self.build_command(source, task_dir, profile_dir, "fods"), env, remaining
            )
            if run.returncode != 0 or not fods.is_file():
                logger.warning(
                    "fods 转换失败，跳过 sheet 元数据: task_id=%s rc=%s %s",
                    task_id, run.returncode, run.describe(),
                )
                return None
            if fods.stat().st_size > self._FODS_MAX_BYTES:
                logger.warning("fods 过大，跳过 sheet 元数据: task_id=%s", task_id)
                return None
            tables = scan_html_tables(produced_html)
            meta = build_sheet_meta(tables, parse_fods(fods))
            logger.info(
                "sheet 元数据: task_id=%s tables=%d verified=%s",
                task_id,
                len(tables),
                [m.verified if m is not None else None for m in meta],
            )
            return meta
        except ConversionError as exc:  # 含"已停止"与第二趟超时：HTML 已就绪，照常交付
            logger.warning("sheet 元数据采集跳过: task_id=%s 原因=%s", task_id, exc)
            return None
        except Exception:  # noqa: BLE001 — 元数据失败不阻断交付
            logger.warning("sheet 元数据采集异常，保留顺序编号: task_id=%s", task_id, exc_info=True)
            return None

    def _spawn_locked(self, command: list, env: dict) -> subprocess.Popen:
        """Popen 与进程注册必须在同一临界区内完成，并在锁内复查 _running：
        否则 stop() 先快照进程集合、convert() 后注册，新进程会逃过 stop 的终止
        逻辑成为孤儿 soffice。"""
        with self._process_lock:
            if not self._running:
                raise ConversionError("LibreOfficeComponent 已停止，取消转换")
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                start_new_session=True,
            )
            self._processes.add(process)
        return process

    def _run_soffice(self, command: list, env: dict, timeout_secs: float) -> _SofficeRun:
        """跑一趟 soffice：超时按进程组先 SIGTERM、宽限期后 SIGKILL；两趟转换
        （html/fods）共用此入口。"""
        process = self._spawn_locked(command, env)
        try:
            stdout, stderr = process.communicate(timeout=timeout_secs)
        except subprocess.TimeoutExpired as exc:
            self._terminate_process_group(process)
            raise ConversionError(f"LibreOffice 转码超时（{timeout_secs:.0f}s）") from exc
        finally:
            with self._process_lock:
                self._processes.discard(process)
        return _SofficeRun(
            process.returncode,
            stdout.decode(errors="replace")[-1000:],
            stderr.decode(errors="replace")[-1000:],
        )

    def build_command(
        self, source: Path, output_dir: Path, profile_dir: Path, target_format: str = "pdf"
    ) -> list[str]:
        return [
            self._executable,
            "--headless",
            "--nologo",
            "--nodefault",
            "--nofirststartwizard",
            "--norestore",
            "--nolockcheck",
            f"-env:UserInstallation={profile_dir.resolve().as_uri()}",
            "--convert-to",
            # fods（flat ODS）= LO 自己的文档模型，xls/xlsx/et 同一条导出路径，
            # 供 sheet_grid 提取隐藏行列与内容坐标
            {"html": "html", "fods": "fods"}.get(target_format, "pdf"),
            "--outdir",
            str(output_dir.resolve()),
            str(source.resolve()),
        ]

    def _terminate_process_group(self, process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGTERM)
            process.wait(timeout=self._config.shutdown_grace_secs)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=10)
        except ProcessLookupError:
            pass
