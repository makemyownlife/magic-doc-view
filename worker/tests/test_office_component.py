import tempfile
import unittest
from pathlib import Path

from config import OfficeConfig
from infrastructure.office_component import LibreOfficeComponent, OfficeComponent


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
