import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from config import TranscodeConfig, WorkerConfig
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

    def convert(self, source_path, task_dir, output_dir, task_id, file_ext, output_name=""):
        raise AssertionError("PDF 直通不应调用 OfficeComponent")


class TaskServiceTest(unittest.TestCase):
    def test_pdf_passthrough_and_status_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pdf"
            source.write_bytes(b"%PDF-1.4\n%%EOF\n")
            config = WorkerConfig(
                work_dir=str(root / "work"),
                transcode=TranscodeConfig(output_dir=str(root / "output")),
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
            config = WorkerConfig(
                work_dir=str(root / "work"),
                transcode=TranscodeConfig(output_dir=str(root / "output")),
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
