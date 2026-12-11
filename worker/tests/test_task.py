import unittest

from domain.errors import TaskValidationError
from domain.task import TranscodeTask


class TranscodeTaskTest(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "task_id": "0123456789abcdef0123456789abcdef",
            "source_url": "https://example.com/a.docx",
            "file_name": "a.docx",
            "file_ext": "DOCX",
        }

    def test_parse(self):
        task = TranscodeTask.from_payload(self.payload)
        self.assertEqual(task.file_ext, "docx")

    def test_url_sha256_parsed_and_artifact_name(self):
        sha = "84a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6"
        task = TranscodeTask.from_payload({**self.payload, "url_sha256": sha.upper()})
        # 统一为小写；产物按 hash 命名（同 URL 跨任务复用同一份）
        self.assertEqual(task.url_sha256, sha)
        self.assertEqual(task.artifact_name, f"{sha}.pdf")

    def test_artifact_name_falls_back_to_task_id(self):
        # 旧 gateway 的 payload 不带 url_sha256 → 缺省合法，产物按 task_id 命名
        task = TranscodeTask.from_payload(self.payload)
        self.assertEqual(task.url_sha256, "")
        self.assertEqual(task.artifact_name, f"{self.payload['task_id']}.pdf")
        self.assertEqual(task.target_format, "pdf")

    def test_xlsx_targets_html_artifact(self):
        # xls/xlsx → HTML 产物（转 PDF 受打印分页影响版式易乱）
        sha = "84a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6"
        for ext in ("xls", "xlsx"):
            task = TranscodeTask.from_payload({**self.payload, "file_ext": ext})
            self.assertEqual(task.target_format, "html")
            self.assertEqual(task.artifact_name, f"{self.payload['task_id']}.html")
        task = TranscodeTask.from_payload({**self.payload, "file_ext": "xlsx", "url_sha256": sha})
        self.assertEqual(task.artifact_name, f"{sha}.html")

    def test_invalid_url_sha256_rejected(self):
        sha = "84a5c5a8b591df2c66748839653f8995c861fef748c5355ef1b9452eee21a9d6"
        invalid_payloads = (
            {**self.payload, "url_sha256": sha[:63]},          # 63 位
            {**self.payload, "url_sha256": sha.upper() + "!"}, # 65 位带非 hex
            {**self.payload, "url_sha256": "../x"},            # 路径穿越形状
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(TaskValidationError):
                    TranscodeTask.from_payload(payload)

    def test_invalid_payloads(self):
        invalid_payloads = (
            {**self.payload, "task_id": "../../tmp/x"},
            {**self.payload, "source_url": ""},
            {**self.payload, "file_ext": "exe"},
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(TaskValidationError):
                    TranscodeTask.from_payload(payload)
