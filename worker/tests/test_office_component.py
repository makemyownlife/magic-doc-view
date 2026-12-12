import tempfile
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
            # 单 sheet：不注入 tab 脚本
            self.assertNotIn("<script>", data)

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
