import os
import tempfile
import unittest

from domain.file_type import detect_type, ext_matches


class FileTypeTest(unittest.TestCase):
    def _fixture(self, content: bytes) -> str:
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as file:
            file.write(content)
            self.addCleanup(os.unlink, file.name)
            return file.name

    def test_magic_detection(self):
        self.assertEqual(detect_type(self._fixture(b"%PDF-1.4\n...")), "pdf")
        self.assertEqual(detect_type(self._fixture(b"PK\x03\x04rest")), "zip")
        self.assertEqual(detect_type(self._fixture(b"\xd0\xcf\x11\xe0rest")), "ole2")
        self.assertEqual(detect_type(self._fixture(b"plain text")), "unknown")
        self.assertEqual(detect_type(self._fixture(b"")), "unknown")

    def test_extension_matches_magic(self):
        self.assertTrue(ext_matches("pdf", "pdf"))
        for extension in ("docx", "xlsx", "pptx"):
            self.assertTrue(ext_matches(extension, "zip"))
        for extension in ("doc", "xls", "ppt"):
            self.assertTrue(ext_matches(extension, "ole2"))
        self.assertFalse(ext_matches("pdf", "zip"))
        self.assertFalse(ext_matches("docx", "ole2"))
        self.assertFalse(ext_matches("exe", "unknown"))
