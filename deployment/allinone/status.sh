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
echo -e "${BLUE}  Doc View AllInOne 服务状态${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 显示容器状态
echo -e "${YELLOW}容器状态:${NC}"
docker compose ps

echo -e "\n${YELLOW}容器详细信息:${NC}"
docker compose ps -a

echo -e "\n${YELLOW}最近的日志 (最后 20 行):${NC}"
docker compose logs --tail=20

echo -e "\n${YELLOW}镜像信息:${NC}"
docker images | grep doc-view-allinone || echo "未找到相关镜像"

echo -e "\n${YELLOW}网络信息:${NC}"
docker network ls | grep docview-shared || echo "未找到 docview-shared 网络"

echo -e "\n${YELLOW}接口探活:${NC}"
# gateway 健康检查在 /health，worker 在 /api/v1/health
for probe in "8094:/health" "8095:/api/v1/health"; do
    port="${probe%%:*}"
    path="${probe#*:}"
    code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:${port}${path}" 2>/dev/null)
    if [ "$code" = "200" ]; then
        echo -e "  ${port}${path}: ${GREEN}200 OK${NC}"
    else
        echo -e "  ${port}${path}: ${YELLOW}HTTP ${code:-无响应}${NC}"
    fi
done

echo -e "\n${BLUE}========================================${NC}\n"
