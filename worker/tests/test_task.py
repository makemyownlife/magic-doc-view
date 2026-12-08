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
