#!/usr/bin/env python3
"""容器 healthcheck：同时探活 gateway（8094 /health）与 worker（8095 /api/v1/health）。"""

import sys
import urllib.request

CHECKS = [
    ("gateway", "http://127.0.0.1:8094/health"),
    ("worker", "http://127.0.0.1:8095/api/v1/health"),
]

for name, url in CHECKS:
    try:
        status = urllib.request.urlopen(url, timeout=4).status
    except Exception as exc:
        print(f"{name} {url} 探活失败: {exc}", file=sys.stderr)
        sys.exit(1)
    if status != 200:
        print(f"{name} {url} 返回 HTTP {status}", file=sys.stderr)
        sys.exit(1)

print("gateway 与 worker 均正常")
