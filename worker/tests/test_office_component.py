import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from component.office_component import (
    LibreOfficeComponent,
    OfficeComponent,
    inline_html_sidecar_images,
    link_html_sidecar_assets,
    polish_html_artifact,
    validate_html_artifact,
)
from config_factory import build_office_config
from domain.errors import ConversionError
from domain.sheet_grid import TableMeta

# 1×1 透明 PNG 常量字节
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n\x2d\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class OfficeComponentTest(unittest.TestCase):
    def test_backend_contract_and_absolute_profile_uri(self):
        component = LibreOfficeComponent(build_office_config(validate_on_start=False))
        self.assertIsInstance(component, OfficeComponent)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            command = component.build_command(
                base / "a.docx",
                base / "out",
                base / "profile",
            )
        profile_arg = next(
            item for item in command if item.startswith("-env:UserInstallation=")
        )
        self.assertTrue(profile_arg.startswith("-env:UserInstallation=file:///"))
        self.assertNotIn("file://./", profile_arg)
        # 缺省目标格式仍是 PDF
        self.assertEqual(command[command.index("--convert-to") + 1], "pdf")

    def test_build_command_html_target(self):
        component = LibreOfficeComponent(build_office_config(validate_on_start=False))
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            command = component.build_command(
                base / "a.xlsx", base / "out", base / "profile", target_format="html"
            )
        self.assertEqual(command[command.index("--convert-to") + 1], "html")
        # fods = 行列结构提取的第二趟（flat ODS）
        fods_command = component.build_command(
            Path(directory) / "a.xlsx", Path(directory) / "out", Path(directory) / "profile",
            target_format="fods",
        )
        self.assertEqual(fods_command[fods_command.index("--convert-to") + 1], "fods")

    def test_convert_forwards_output_name(self):
        # output_name（如 {url_sha256}.pdf）透传给 _convert_with_slot，由它决定最终文件名
        component = LibreOfficeComponent(build_office_config(validate_on_start=False))
        component.start()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "src.docx"
            source.write_bytes(b"PK\x03\x04")
            with patch.object(component, "_convert_with_slot") as inner:
                component.convert(source, base / "task", base / "out", "a" * 32, "docx", "ab.pdf")
            inner.assert_called_once()
            self.assertEqual(inner.call_args.args[5], "ab.pdf")

    def test_validate_html_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            ok = Path(directory) / "ok.html"
            ok.write_bytes(b"\xef\xbb\xbf<!DOCTYPE html>\n<html><table><tr><td>1</table></html>")
            validate_html_artifact(ok)  # 不抛即通过
            bad = Path(directory) / "bad.html"
            bad.write_bytes(b"not html at all")
            with self.assertRaises(ConversionError):
                validate_html_artifact(bad)
            no_table = Path(directory) / "no_table.html"
            no_table.write_bytes(b"<html><body><p>empty</p></body></html>")
            with self.assertRaises(ConversionError):
                validate_html_artifact(no_table)

    def test_inline_html_sidecar_images(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "t_html_1.png").write_bytes(PNG_BYTES)
            html = base / "t.html"
            html.write_bytes(
                b'<html><table><tr><td><img src="t_html_1.png"></td>'
                b'<td><img src="https://x/y.png"></td>'
                b'<td><img src="missing.png"></td>'
                b'<td><img src="../escape.png"></td>'
                b'<td><img src="data:image/png;base64,AAAA"></td></tr></table></html>'
            )
            count = inline_html_sidecar_images(html, sidecar_dir=base)
            self.assertEqual(count, 1)
            data = html.read_bytes()
            self.assertIn(b'data:image/png;base64,', data)
            # 外链 / 缺失 / 穿越 / data URI 均原样保留
            self.assertIn(b'src="https://x/y.png"', data)
            self.assertIn(b'src="missing.png"', data)
            self.assertIn(b'src="../escape.png"', data)
            self.assertIn(b'src="data:image/png;base64,AAAA"', data)
            self.assertNotIn(b'src="t_html_1.png"', data)

    def test_link_html_sidecar_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            out = base / "output"
            out.mkdir()
            sha = "84a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6"
            (base / "t_html_1.png").write_bytes(PNG_BYTES)
            (base / "t_html_2.jpg").write_bytes(b"jpeg")
            html = base / "t.html"
            html.write_text(
                '<html><table><tr>'
                '<td><img src="t_html_1.png"></td>'
                '<td><img src="t_html_1.png"></td>'   # 同引用重复出现：只移动一次
                '<td><img src="t_html_2.jpg"></td>'
                '<td><img src="https://x/y.png"></td>'  # 外链不动
                '<td><img src="missing.png"></td>'      # 缺失不动
                '</tr></table></html>',
                encoding="utf-8",
            )
            count = link_html_sidecar_assets(
                html, sidecar_dir=base, output_dir=out,
                base_url="/api/doc/asset", key=sha, task_id="a" * 32,
            )
            self.assertEqual(count, 2)
            data = html.read_text(encoding="utf-8")
            self.assertIn(f'src="/api/doc/asset/{sha}/img1.png"', data)
            self.assertIn(f'src="/api/doc/asset/{sha}/img2.jpg"', data)
            self.assertNotIn('src="t_html_1.png"', data)
            self.assertIn('src="https://x/y.png"', data)
            self.assertIn('src="missing.png"', data)
            # sidecar 已移入 assets/{sha}/，无暂存残留
            assets = sorted(p.name for p in (out / "assets" / sha).iterdir())
            self.assertEqual(assets, ["img1.png", "img2.jpg"])

    def test_polish_html_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            html = Path(directory) / "t.html"
            html.write_text(
                "<html><head><style>body { font-size:x-small }</style></head><body><hr>"
                "<p><center><h1>Overview</h1><A HREF='#table0'>Sheet1</A></center></p><hr>"
                '<A NAME="table0"><h1>Sheet 1: <em>Sheet1</em></h1></A>'
                "<table cellspacing='0'><tr><td>1</td></tr></table></body></html>",
                encoding="utf-8",
            )
            polish_html_artifact(html)
            data = html.read_text(encoding="utf-8")
            self.assertNotIn("Overview", data)
            self.assertIn('<h1 class="mdv-sheet-title">Sheet 1:', data)
            self.assertIn('<center class="mdv-nav">', data)
            self.assertNotIn("</center></p>", data.lower())
            self.assertIn("font-size: 13px", data)          # 覆盖 LO 的 x-small
            self.assertIn("border: 1px solid #e4e7ed", data)  # 网格线
            self.assertIn("width=device-width", data)       # 移动端 viewport
            # 注入样式必须位于 LO 样式块之后（级联后写者胜出）
            self.assertLess(data.index("font-size:x-small"), data.index("font-size: 13px"))
            # 单 sheet：不注入 tab 脚本（唯一 <script> 是网格脚本）；无元数据节点
            self.assertEqual(data.count("<script>"), 1)
            self.assertIn("mdv-grid", data)
            self.assertNotIn('id="mdv-sheet-meta"', data)

    def test_polish_multi_sheet_injects_tabs(self):
        with tempfile.TemporaryDirectory() as directory:
            html = Path(directory) / "t.html"
            html.write_text(
                "<html><head></head><body><hr>"
                "<p><center><h1>Overview</h1>"
                "<A HREF='#table0'>价目表</A><br><A HREF='#table1'>说明</A><br>"
                "</center></p><hr>"
                '<A NAME="table0"><h1>Sheet 1: <em>价目表</em></h1></A>'
                "<table><tr><td>1</td></tr></table><hr>"
                '<A NAME="table1"><h1>Sheet 2: <em>说明</em></h1></A>'
                "<table><tr><td>2</td></tr></table></body></html>",
                encoding="utf-8",
            )
            polish_html_artifact(html)
            data = html.read_text(encoding="utf-8")
            # 多 sheet：顶部导航整块移除（CSS 里的 .mdv-nav 规则不区分），tab 脚本注入
            self.assertNotIn('<center class="mdv-nav">', data)
            self.assertNotIn("Overview", data)
            self.assertIn("<script>", data)
            self.assertIn("mdv-tabs", data)
            self.assertIn('class="mdv-sheet-title"', data)

    def test_polish_injects_sheet_meta_json_before_grid_script(self):
        with tempfile.TemporaryDirectory() as directory:
            html = Path(directory) / "t.html"
            html.write_text(
                '<html><head></head><body><table cellspacing="0">'
                "<colgroup width='64'></colgroup><tr><td>1</td></tr></table></body></html>",
                encoding="utf-8",
            )
            meta = TableMeta(
                sheet_index=0, rows=[(4, 4)], cols=[(0, 1), (2, 2)], extra=0, verified=True
            )
            polish_html_artifact(html, sheet_meta=[meta])
            data = html.read_text(encoding="utf-8")
            self.assertIn('id="mdv-sheet-meta"', data)
            self.assertIn('"rows":[[4,4]]', data)
            self.assertIn('"cols":[[0,1],[2,2]]', data)
            # 注入顺序即执行顺序：元数据先于网格脚本（tab 脚本单 sheet 不注入）
            self.assertLess(data.index('id="mdv-sheet-meta"'), data.index("function colName"))


class _FakeProcess:
    """_spawn_locked 的替身：记录 communicate 收到的超时，可延迟可指定退出码。"""

    def __init__(self, delay=0.0, returncode=0):
        self._delay = delay
        self.returncode = returncode
        self.last_timeout = None

    def communicate(self, timeout=None):
        self.last_timeout = timeout
        if self._delay:
            time.sleep(self._delay)
        return b"", b""


# 最小 flat ODS：一个可见 sheet，A1 = "1"（命名空间与 domain/sheet_grid 一致）
_MINI_FODS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" office:version="1.2">'
    "<office:body><office:spreadsheet>"
    '<table:table table:name="S1"><table:table-column/>'
    '<table:table-row><table:table-cell office:value-type="string">'
    "<text:p>1</text:p></table:table-cell></table:table-row></table:table>"
    "</office:spreadsheet></office:body></office:document>"
)
_MINI_HTML = (
    '<html><body><table cellspacing="0" border="0">'
    '<colgroup width="64"></colgroup><tr><td>1</td></tr></table></body></html>'
)


class CollectSheetMetaTest(unittest.TestCase):
    """第二趟 fods 采集：预算拆分与失败降级（不打真实 soffice）。"""

    def _component(self) -> LibreOfficeComponent:
        component = LibreOfficeComponent(build_office_config(validate_on_start=False))
        component._running = True
        return component

    def test_uses_remaining_budget_and_aligns(self):
        component = self._component()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / "t.fods").write_text(_MINI_FODS, encoding="utf-8")
            html = base / "t.html"
            html.write_text(_MINI_HTML, encoding="utf-8")
            fods_run = _FakeProcess(delay=0.3)
            with patch.object(component, "_spawn_locked", return_value=fods_run):
                meta = component._collect_sheet_meta(
                    base / "t.xlsx", base, base / "profile", {}, "t", html,
                    time.monotonic() + 20,
                )
            # 第二趟只拿剩余预算（≈20s），不是完整 task_timeout_secs
            self.assertGreater(fods_run.last_timeout, 15)
            self.assertLessEqual(fods_run.last_timeout, 20)
            self.assertIsNotNone(meta)
            self.assertTrue(meta[0].verified)
            self.assertEqual(meta[0].rows, [(1, 1)])
            self.assertEqual(meta[0].cols, [(0, 1)])

    def test_skips_when_budget_below_minimum(self):
        component = self._component()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(component, "_spawn_locked") as mocked:
                meta = component._collect_sheet_meta(
                    base / "t.xlsx", base, base / "profile", {}, "t",
                    base / "t.html", time.monotonic() + 2,
                )
            mocked.assert_not_called()  # 预算不足，第二趟根本不发起
            self.assertIsNone(meta)

    def test_fods_conversion_failure_returns_none(self):
        component = self._component()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            html = base / "t.html"
            html.write_text(_MINI_HTML, encoding="utf-8")
            failed = _FakeProcess(returncode=1)
            with patch.object(component, "_spawn_locked", return_value=failed):
                meta = component._collect_sheet_meta(
                    base / "t.xlsx", base, base / "profile", {}, "t", html,
                    time.monotonic() + 60,
                )
            self.assertIsNone(meta)  # HTML 产物不受影响，页内退化为顺序编号

    def test_missing_fods_file_returns_none(self):
        component = self._component()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            html = base / "t.html"
            html.write_text(_MINI_HTML, encoding="utf-8")
            ok = _FakeProcess()  # 退出码 0 但 fods 没落盘
            with patch.object(component, "_spawn_locked", return_value=ok):
                meta = component._collect_sheet_meta(
                    base / "t.xlsx", base, base / "profile", {}, "t", html,
                    time.monotonic() + 60,
                )
            self.assertIsNone(meta)
