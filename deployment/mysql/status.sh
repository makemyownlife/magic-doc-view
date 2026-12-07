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

if [ -f .env ]; then
    . .env
fi

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  MySQL 服务状态${NC}"
echo -e "${BLUE}========================================${NC}\n"

echo -e "${YELLOW}容器状态:${NC}"
docker compose ps

echo -e "\n${YELLOW}镜像信息:${NC}"
docker images | grep -E "^mysql" || echo "未找到相关镜像"

echo -e "\n${YELLOW}数据目录:${NC}"
echo -e "${MYSQL_DATA_DIR:-./data}"

echo -e "\n${YELLOW}最近的日志 (最后 20 行):${NC}"
docker compose logs --tail=20

echo -e "\n${BLUE}========================================${NC}\n"
