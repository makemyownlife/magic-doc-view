import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from config import OfficeConfig
from component.office_component import LibreOfficeComponent, OfficeComponent


class OfficeComponentTest(unittest.TestCase):
    def test_backend_contract_and_absolute_profile_uri(self):
        component = LibreOfficeComponent(OfficeConfig(validate_on_start=False))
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

    def test_convert_forwards_output_name(self):
        # output_name（如 {url_sha256}.pdf）透传给 _convert_with_slot，由它决定最终文件名
        component = LibreOfficeComponent(OfficeConfig(validate_on_start=False))
        component.start()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "src.docx"
            source.write_bytes(b"PK\x03\x04")
            with patch.object(component, "_convert_with_slot") as inner:
                component.convert(source, base / "task", base / "out", "a" * 32, "docx", "ab.pdf")
            inner.assert_called_once()
            self.assertEqual(inner.call_args.args[5], "ab.pdf")
