import os
import tempfile
import unittest

from config import ConfigError, load_config

# 完整配置样例：同时也是"必填键清单"的活文档
FULL_YAML = """
name: doc-view-worker
environment: prod

redis:
  host: "redis-host"
  port: 6379
  db: 11
  password: "secret"

queue:
  transcode_queue: "docview:transcode:queue"
  dead_queue: "docview:transcode:dead"
  concurrency: 3
  poll_timeout: 7

office:
  executable: "/usr/bin/soffice"
  pool_size: 4
  queue_timeout_secs: 90
  startup_timeout_secs: 20
  task_timeout_secs: 600
  shutdown_grace_secs: 8
  validate_on_start: false

transcode:
  output_dir: "/data/preview"
  download_max_mb: 80
  download_timeout_secs: 90
  status_key_prefix: "docview:task:"
  status_ttl_secs: 86400

http:
  host: "0.0.0.0"
  port: 8096
  enabled: false
  upload_max_mb: 30

work_dir: "/tmp/work"
log_level: "debug"
"""


def _write_yaml(text: str) -> str:
    file = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    file.write(text)
    file.close()
    return file.name


class ConfigTest(unittest.TestCase):
    def test_missing_file_raises(self):
        # 约定：不设代码默认值，缺配置文件直接报错（而不是静默用默认配置跑）
        with self.assertRaises(ConfigError) as ctx:
            load_config("/no/such/path.yaml")
        self.assertIn("/no/such/path.yaml", str(ctx.exception))

    def test_missing_key_raises_with_dotted_path(self):
        # 从完整配置里删掉 queue.concurrency：报错要指名道姓（含配置文件路径与点路径键名）
        path = _write_yaml(FULL_YAML.replace("  concurrency: 3\n", ""))
        try:
            with self.assertRaises(ConfigError) as ctx:
                load_config(path)
        finally:
            os.unlink(path)
        message = str(ctx.exception)
        self.assertIn("queue.concurrency", message)
        self.assertIn(path, message)

    def test_full_yaml_parses(self):
        path = _write_yaml(FULL_YAML)
        try:
            config = load_config(path)
        finally:
            os.unlink(path)
        self.assertEqual(config.environment, "prod")
        self.assertEqual(config.redis.host, "redis-host")
        self.assertEqual(config.redis.db, 11)
        self.assertEqual(config.redis.build_url(), "redis://:secret@redis-host:6379/11")
        self.assertEqual(config.queue.concurrency, 3)
        self.assertEqual(config.queue.poll_timeout, 7)
        self.assertEqual(config.office.pool_size, 4)
        self.assertEqual(config.office.task_timeout_secs, 600)
        self.assertFalse(config.office.validate_on_start)
        self.assertEqual(config.transcode.output_dir, "/data/preview")
        self.assertFalse(config.http.enabled)
        self.assertEqual(config.http.port, 8096)
        # log_level 统一大写
        self.assertEqual(config.log_level, "DEBUG")

    def test_legacy_soffice_timeout_is_supported(self):
        # 旧配置键 transcode.soffice_timeout_secs 仍兼容（office.task_timeout_secs 缺省时）
        path = _write_yaml(
            FULL_YAML.replace("  task_timeout_secs: 600\n", "")
            .replace(
                'status_key_prefix: "docview:task:"',
                'soffice_timeout_secs: 123\n  status_key_prefix: "docview:task:"',
            )
        )
        try:
            config = load_config(path)
        finally:
            os.unlink(path)
        self.assertEqual(config.office.task_timeout_secs, 123)


if __name__ == "__main__":
    unittest.main()
