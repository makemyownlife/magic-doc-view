import json
import unittest

from component.status_component import RedisTaskStatusStore
from config_factory import build_config


class FakeRedis:
    def __init__(self):
        self.values = {}

    def setex(self, key, ttl, value):
        self.values[key] = (ttl, value)


class StatusStoreTest(unittest.TestCase):
    def test_success_contract(self):
        client = FakeRedis()
        store = RedisTaskStatusStore(client, build_config())
        store.report_success("t-1", "t-1.pdf")

        ttl, raw = client.values["docview:task:t-1"]
        payload = json.loads(raw)
        self.assertEqual(ttl, 604800)
        self.assertEqual(payload["task_id"], "t-1")
        self.assertEqual(payload["status"], "success")
        self.assertEqual(payload["preview_path"], "t-1.pdf")
        self.assertEqual(payload["error_code"], 0)
        self.assertIsInstance(payload["error_msg"], str)
        self.assertEqual(len(payload["finished_at"]), 19)
