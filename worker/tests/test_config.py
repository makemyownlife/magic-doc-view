import os
import tempfile
import unittest

from config import load_config


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        config = load_config("/no/such/path.yaml")
        self.assertEqual(config.transcode.output_dir, "./data/preview")
        self.assertEqual(config.office.pool_size, 2)
        self.assertEqual(config.office.task_timeout_secs, 300)
        self.assertEqual(config.transcode.status_key_prefix, "docview:task:")
        self.assertEqual(config.transcode.status_ttl_secs, 604800)

    def test_yaml_override(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as file:
            file.write("transcode:\n  output_dir: /tmp/preview\n  download_max_mb: 10\n")
            path = file.name
        try:
            config = load_config(path)
        finally:
            os.unlink(path)
        self.assertEqual(config.transcode.output_dir, "/tmp/preview")
        self.assertEqual(config.transcode.download_max_mb, 10)
        self.assertEqual(config.office.task_timeout_secs, 300)

    def test_legacy_soffice_timeout_is_supported(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as file:
            file.write("transcode:\n  soffice_timeout_secs: 123\n")
            path = file.name
        try:
            config = load_config(path)
        finally:
            os.unlink(path)
        self.assertEqual(config.office.task_timeout_secs, 123)
