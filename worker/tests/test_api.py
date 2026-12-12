"""HTTP 直转接口测试（FastAPI TestClient，覆盖路由层而非仅 service 层）。

TestClient 会把响应收尾阶段（background task）的异常原样抛出，
因此这里能抓到「转换成功但收尾报错」一类问题。
"""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from api.server import create_app
from config_factory import build_config
from converter.base import BaseConverter, ConversionContext
from service.direct_convert_service import DirectConvertService


class FakeConverter(BaseConverter):
    def convert(self, context: ConversionContext) -> Path:
        context.output_dir.mkdir(parents=True, exist_ok=True)
        target = context.output_dir / f"{context.task.task_id}.pdf"
        target.write_bytes(b"%PDF-1.4\n%%EOF\n")
        return target


class FakeConverterFactory:
    def get(self, file_ext: str) -> BaseConverter:
        return FakeConverter()


class ApiTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        config = build_config(work_dir=str(self.root / "work"))
        self.client = TestClient(create_app(DirectConvertService(config, FakeConverterFactory())))

    def tearDown(self):
        self._tmp.cleanup()

    def _http_dir_files(self):
        return [p.name for p in (self.root / "work" / "http").iterdir() if p.is_file()]

    def test_convert_returns_pdf_and_cleans_up_after_response(self):
        response = self.client.post(
            "/api/v1/convert",
            files={"file": ("report.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertIn('filename="report.pdf"', response.headers["content-disposition"])
        self.assertTrue(response.content.startswith(b"%PDF-"))
        # 响应发送完后 background task 删除产物
        self.assertEqual(self._http_dir_files(), [])

    def test_unsupported_extension_returns_common_result(self):
        response = self.client.post(
            "/api/v1/convert", files={"file": ("tool.exe", b"MZ\x90\x00", "application/octet-stream")}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], 1000700002)

    def test_magic_mismatch_returns_common_result(self):
        response = self.client.post(
            "/api/v1/convert", files={"file": ("fake.docx", b"plain text", "application/octet-stream")}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], 1000700002)

    def test_missing_file_is_wrapped_as_common_result(self):
        response = self.client.post("/api/v1/convert")
        self.assertEqual(response.status_code, 422)
        body = response.json()
        self.assertEqual(body["code"], 400)
        self.assertIn("code", body)
        self.assertNotIn("detail", body)

    def test_unknown_path_is_wrapped_as_common_result(self):
        response = self.client.get("/api/v1/nope")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], 404)

    def test_health(self):
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"code": 0, "msg": "", "data": {"status": "ok", "service": "doc-view-worker"}})


if __name__ == "__main__":
    unittest.main()
