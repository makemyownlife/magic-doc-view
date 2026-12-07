#!/bin/bash

# 获取脚本目录，确保在正确路径执行
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# 简约重启：先停止再启动
./stop.sh && ./start.sh
