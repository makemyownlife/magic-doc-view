import tempfile
import unittest
from pathlib import Path

from config import WorkerConfig
from converter.base import BaseConverter, ConversionContext
from domain.errors import FormatMismatchError, UnsupportedFormatError
from service.direct_convert_service import DirectConvertService


class FakeConverter(BaseConverter):
    """记录调用参数并把源文件复制为 PDF，模拟 LibreOffice 产物。"""

    def __init__(self):
        self.calls = []

    def convert(self, context: ConversionContext) -> Path:
        self.calls.append((context.task.file_ext, context.source_path.name))
        context.output_dir.mkdir(parents=True, exist_ok=True)
        target = context.output_dir / f"{context.task.task_id}.pdf"
        target.write_bytes(b"%PDF-1.4\n%%EOF\n")
        return target


class FakeConverterFactory:
    """记录按扩展名的分发，直接返回桩转换器。"""

    def __init__(self, converter: BaseConverter):
        self._converter = converter
        self.get_calls = []

    def get(self, file_ext: str) -> BaseConverter:
        self.get_calls.append(file_ext)
        return self._converter


class DirectConvertServiceTest(unittest.TestCase):
    def _make_service(self, root: Path):
        config = WorkerConfig(work_dir=str(root / "work"))
        converter = FakeConverter()
        factory = FakeConverterFactory(converter)
        return DirectConvertService(config, factory), converter, factory

    def test_pdf_passthrough_writes_output_and_cleans_task_dir(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service, _, factory = self._make_service(root)
            pdf_path, download_name = service.convert("report.pdf", b"%PDF-1.4\n%%EOF\n")
            self.assertTrue(pdf_path.exists())
            self.assertEqual(download_name, "report.pdf")
            # 产物目录只有 PDF，任务目录已清理
            http_dir = root / "work" / "http"
            self.assertEqual([p.name for p in http_dir.iterdir() if p.is_file()], [pdf_path.name])
            self.assertEqual(factory.get_calls, ["pdf"])

    def test_office_document_routes_to_office_converter(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service, converter, factory = self._make_service(root)
            # OLE2 魔数（doc/xls/ppt 旧版二进制）
            content = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64
            pdf_path, download_name = service.convert("合同.doc", content)
            self.assertTrue(pdf_path.exists())
            self.assertEqual(download_name, "合同.pdf")
            self.assertEqual(factory.get_calls, ["doc"])
            self.assertEqual(converter.calls[0][0], "doc")

    def test_unsupported_extension_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service, _, _ = self._make_service(root)
            with self.assertRaises(UnsupportedFormatError):
                service.convert("virus.exe", b"MZ\x90\x00")

    def test_magic_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service, _, _ = self._make_service(root)
            # 扩展名 docx，内容却是 PDF 魔数
            with self.assertRaises(FormatMismatchError):
                service.convert("fake.docx", b"%PDF-1.4\n%%EOF\n")

    def test_cleanup_removes_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service, _, _ = self._make_service(root)
            pdf_path, _ = service.convert("a.pdf", b"%PDF-1.4\n%%EOF\n")
            service.cleanup(pdf_path)
            self.assertFalse(pdf_path.exists())


if __name__ == "__main__":
    unittest.main()
