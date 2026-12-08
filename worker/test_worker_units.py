"""worker 单元测试（裸 assert，无 pytest 依赖）：python test_worker_units.py"""

import os
import sys
import tempfile

from filetype import detect_type, ext_matches
from transcoder import route

os.environ.setdefault("CONFIG_PATH", "config.yaml")


def test_filetype():
    # 魔数矩阵
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(b"%PDF-1.4\n...")
        pdf_path = f.name
    assert detect_type(pdf_path) == "pdf"

    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(b"PK\x03\x04" + b"rest")
        zip_path = f.name
    assert detect_type(zip_path) == "zip"

    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(b"\xd0\xcf\x11\xe0" + b"rest")
        ole_path = f.name
    assert detect_type(ole_path) == "ole2"

    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(b"plain text")
        txt_path = f.name
    assert detect_type(txt_path) == "unknown"

    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.truncate(0)
        empty_path = f.name
    assert detect_type(empty_path) == "unknown"

    # 扩展名-魔数交叉校验矩阵
    assert ext_matches("pdf", "pdf")
    assert ext_matches("docx", "zip") and ext_matches("xlsx", "zip") and ext_matches("pptx", "zip")
    assert ext_matches("doc", "ole2") and ext_matches("xls", "ole2") and ext_matches("ppt", "ole2")
    assert not ext_matches("pdf", "zip")
    assert not ext_matches("docx", "ole2")
    assert not ext_matches("exe", "unknown")

    for p in (pdf_path, zip_path, ole_path, txt_path, empty_path):
        os.unlink(p)
    print("test_filetype ok")


def test_route():
    # 路由矩阵
    assert route("pdf", "pdf") == "passthrough"
    assert route("pdf", "zip") == "unsupported"      # 伪装 pdf（扩展名 pdf 魔数不符）
    for ext in ("doc", "docx", "xls", "xlsx", "ppt", "pptx"):
        assert route(ext, "zip" if ext.endswith("x") else "ole2") == "soffice"
    assert route("exe", "unknown") == "unsupported"
    assert route("txt", "unknown") == "unsupported"
    print("test_route ok")


def test_config():
    from config import load_config

    # 默认值（文件缺失）
    cfg = load_config("/no/such/path.yaml")
    assert cfg.transcode.output_dir == "./data/preview"
    assert cfg.transcode.soffice_timeout_secs == 300
    assert cfg.transcode.status_key_prefix == "docview:task:"
    assert cfg.transcode.status_ttl_secs == 604800

    # yaml 覆盖
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        f.write("transcode:\n  output_dir: /tmp/preview\n  download_max_mb: 10\n")
        path = f.name
    cfg = load_config(path)
    os.unlink(path)
    assert cfg.transcode.output_dir == "/tmp/preview"
    assert cfg.transcode.download_max_mb == 10
    assert cfg.transcode.soffice_timeout_secs == 300  # 未覆盖字段仍取默认
    print("test_config ok")


def test_status_contract():
    import json

    import status as status_mod

    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)  # status 不依赖工作目录，仅防意外
        from config import WorkerConfig

        config = WorkerConfig()
        task_id = "t-1"

        class FakeRedis:
            def __init__(self):
                self.store = {}

            def setex(self, key, ttl, value):
                self.store[key] = (ttl, value)

        fake = FakeRedis()
        status_mod.report(fake, config, task_id, "success", preview_path=f"{task_id}.pdf")
        key = status_mod.status_key(config, task_id)
        ttl, raw = fake.store[key]
        assert ttl == 604800
        parsed = json.loads(raw)
        # 与 gateway WorkerStatus 反序列化字段对齐
        assert parsed["task_id"] == task_id
        assert parsed["status"] == "success"
        assert parsed["preview_path"] == "t-1.pdf"
        assert parsed["error_code"] == 0
        assert isinstance(parsed["error_msg"], str)
        assert len(parsed["finished_at"]) == 19
    print("test_status_contract ok")


if __name__ == "__main__":
    sys.exitcode = 0
    for fn in (test_filetype, test_route, test_config, test_status_contract):
        fn()
    print("全部通过")
