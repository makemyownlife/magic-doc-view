import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from config_factory import build_config, build_transcode_config
from converter.factory import ConverterFactory
from domain.task import TranscodeTask
from component.office_component import OfficeComponent
from component.status_component import RedisTaskStatusStore
from service.task_service import TranscodeTaskService


class FakeRedis:
    def __init__(self):
        self.values = {}

    def setex(self, key, ttl, value):
        self.values[key] = (ttl, value)


class UnusedOfficeComponent(OfficeComponent):
    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def convert(self, source_path, task_dir, output_dir, task_id, file_ext, output_name="", *, target_format="pdf", assets_base_url=""):
        raise AssertionError("PDF 直通不应调用 OfficeComponent")


class FakeHtmlOfficeComponent(OfficeComponent):
    """模拟 LibreOffice 的 xlsx → html 转换：产出 html + sidecar png"""

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def convert(self, source_path, task_dir, output_dir, task_id, file_ext, output_name="", *, target_format="pdf", assets_base_url=""):
        self.calls = self.calls if hasattr(self, "calls") else []
        self.calls.append(target_format)
        self.asset_base_urls = getattr(self, "asset_base_urls", [])
        self.asset_base_urls.append(assets_base_url)
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / f"{task_id}.html").write_bytes(
            b'<html><table><tr><td><img src="' + task_id.encode() + b'_html_1.png"></td></tr></table></html>'
        )
        (task_dir / f"{task_id}_html_1.png").write_bytes(b"png")
        final = output_dir / (output_name or f"{task_id}.{target_format}")
        final.write_bytes((task_dir / f"{task_id}.html").read_bytes())
        return final


class TaskServiceTest(unittest.TestCase):
    def test_pdf_passthrough_and_status_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            source.write_bytes(b"%PDF-1.4\n%%EOF\n")
            config = build_config(
                work_dir=str(root / "work"),
                transcode=build_transcode_config(output_dir=str(root / "output")),
            )
            client = FakeRedis()
            service = TranscodeTaskService(
                config,
                ConverterFactory(UnusedOfficeComponent()),
                RedisTaskStatusStore(client, config),
            )
            task = TranscodeTask.from_payload(
                {
                    "task_id": "0123456789abcdef0123456789abcdef",
                    "source_url": "https://example.com/a.pdf",
                    "file_name": "a.pdf",
                    "file_ext": "pdf",
                }
            )

            with patch(
                "service.task_service.download",
                return_value=str(source),
            ):
                service.process(task)

            output = root / "output" / f"{task.task_id}.pdf"
            self.assertTrue(output.read_bytes().startswith(b"%PDF-"))
            self.assertFalse(list((root / "output").glob("*.tmp")))
            _, raw = client.values[f"docview:task:{task.task_id}"]
            self.assertEqual(json.loads(raw)["status"], "success")

    def test_pdf_passthrough_writes_sha_named_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            source.write_bytes(b"%PDF-1.4\n%%EOF\n")
            config = build_config(
                work_dir=str(root / "work"),
                transcode=build_transcode_config(output_dir=str(root / "output")),
            )
            client = FakeRedis()
            service = TranscodeTaskService(
                config,
                ConverterFactory(UnusedOfficeComponent()),
                RedisTaskStatusStore(client, config),
            )
            sha = "84a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6"
            task = TranscodeTask.from_payload(
                {
                    "task_id": "fedcba9876543210fedcba9876543210",
                    "source_url": "https://example.com/a.pdf",
                    "file_name": "a.pdf",
                    "file_ext": "pdf",
                    "url_sha256": sha,
                }
            )

            with patch(
                "service.task_service.download",
                return_value=str(source),
            ):
                service.process(task)

            # 产物按 url_sha256 命名（gateway 据此跨任务复用），不留 task_id 命名的副本
            output = root / "output" / f"{sha}.pdf"
            self.assertTrue(output.read_bytes().startswith(b"%PDF-"))
            self.assertFalse((root / "output" / f"{task.task_id}.pdf").exists())
            self.assertFalse(list((root / "output").glob("*.tmp")))
            _, raw = client.values[f"docview:task:{task.task_id}"]
            self.assertEqual(json.loads(raw)["preview_path"], f"{sha}.pdf")

    def test_xlsx_writes_html_artifact_and_status_contract(self):
        # xlsx → HTML 分支：state 回写 preview_path 以 .html 结尾，Office 收到 target_format=html
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.xlsx"
            source.write_bytes(b"PK\x03\x04fake-xlsx")
            config = build_config(
                work_dir=str(root / "work"),
                transcode=build_transcode_config(output_dir=str(root / "output")),
            )
            client = FakeRedis()
            office = FakeHtmlOfficeComponent()
            service = TranscodeTaskService(
                config,
                ConverterFactory(office),
                RedisTaskStatusStore(client, config),
            )
            sha = "94a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6"
            task = TranscodeTask.from_payload(
                {
                    "task_id": "0123456789abcdef0123456789abcdef",
                    "source_url": "https://example.com/a.xlsx",
                    "file_name": "a.xlsx",
                    "file_ext": "xlsx",
                    "url_sha256": sha,
                }
            )

            with patch(
                "service.task_service.download",
                return_value=str(source),
            ):
                service.process(task)

            self.assertEqual(office.calls, ["html"])
            self.assertEqual(office.asset_base_urls, ["/api/doc/asset"])
            output = root / "output" / f"{sha}.html"
            self.assertTrue(output.is_file())
            # 产物目录只有单个自包含文件：sidecar 不泄漏（该 stub 自己也不落 sidecar）
            self.assertEqual([p.name for p in (root / "output").iterdir()], [f"{sha}.html"])
            _, raw = client.values[f"docview:task:{task.task_id}"]
            self.assertEqual(json.loads(raw)["preview_path"], f"{sha}.html")
