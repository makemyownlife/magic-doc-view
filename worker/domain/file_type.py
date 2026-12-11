"""文件魔数检测（纯函数，可单测）。

下载完成后的真实类型检测：不信 URL 扩展名，读文件前若干字节比对魔数。
与扩展名交叉校验（ext_matches）可发现伪装文件，转码前尽早失败。
"""

import os

# 常见格式魔数（前 8 字节内可判定）
MAGIC = {
    "pdf": b"%PDF-",
    "zip": b"PK\x03\x04",       # docx/xlsx/pptx 等 OOXML 均为 zip 容器
    "ole2": b"\xd0\xcf\x11\xe0",  # doc/xls/ppt 等旧版二进制为 OLE2 复合文档
}


def detect_type(path: str) -> str:
    """按魔数检测文件真实类型，返回 pdf/zip/ole2，无法识别返回 unknown。"""
    size = os.path.getsize(path)
    if size == 0:
        return "unknown"
    with open(path, "rb") as f:
        head = f.read(8)
    for kind, magic in MAGIC.items():
        if head.startswith(magic):
            return kind
    return "unknown"


def ext_matches(ext: str, detected: str) -> bool:
    """扩展名与魔数是否相符（用于伪装检测）。"""
    mapping = {
        "pdf": {"pdf"},
        "docx": {"zip"},
        "xlsx": {"zip"},
        "pptx": {"zip"},
        "doc": {"ole2"},
        "xls": {"ole2"},
        "ppt": {"ole2"},
        # 金山 WPS 家族（wps 文字 / et 表格 / dps 演示）为 OLE2 复合文档，
        # 兼容保存为 OOXML 时是 zip 容器
        "wps": {"ole2", "zip"},
        "et": {"ole2", "zip"},
        "dps": {"ole2", "zip"},
        # OFD（GB/T 33190 版式文档）为 zip 容器（内含 OFD.xml）
        "ofd": {"zip"},
    }
    expected = mapping.get(ext)
    return expected is not None and detected in expected
