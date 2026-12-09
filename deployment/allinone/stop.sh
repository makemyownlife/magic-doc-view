#!/bin/bash

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# 脚本目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Doc View AllInOne 停止脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 检查是否有运行中的容器
RUNNING=$(docker compose ps -q 2>/dev/null | wc -l)
if [ "$RUNNING" -eq 0 ]; then
    echo -e "${YELLOW}没有检测到运行中的容器${NC}"
    exit 0
fi

echo -e "${YELLOW}停止 Doc View AllInOne 服务...${NC}"
# 最坏单任务 = 下载 60s + 转码 300s = 360s，容器已配 stop_grace_period: 390s，此处等待其优雅退出
docker compose down

echo -e "\n${GREEN}========================================${NC}"
echo -e "${GREEN}  Doc View AllInOne 已停止${NC}"
echo -e "${GREEN}========================================${NC}\n"
echo -e "${YELLOW}提示: 数据目录（data/）与日志（logs/）不会被删除${NC}\n"
