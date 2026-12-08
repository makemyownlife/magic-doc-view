import tempfile
import unittest
from pathlib import Path

from config import OfficeConfig
from infrastructure.office_manager import LibreOfficeManager, OfficeManager


class OfficeManagerTest(unittest.TestCase):
    def test_backend_contract_and_absolute_profile_uri(self):
        manager = LibreOfficeManager(OfficeConfig(validate_on_start=False))
        self.assertIsInstance(manager, OfficeManager)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            command = manager.build_command(
                base / "a.docx",
                base / "out",
                base / "profile",
            )
        profile_arg = next(
            item for item in command if item.startswith("-env:UserInstallation=")
        )
        self.assertTrue(profile_arg.startswith("-env:UserInstallation=file:///"))
        self.assertNotIn("file://./", profile_arg)
