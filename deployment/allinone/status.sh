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
# gateway 从宿主机探（/health），顺带验证 8094 端口映射是通的
code=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:8094/health" 2>/dev/null)
if [ "$code" = "200" ]; then
    echo -e "  8094/health: ${GREEN}200 OK${NC}"
else
    echo -e "  8094/health: ${YELLOW}HTTP ${code:-无响应}${NC}"
fi
# worker 的 8095 只在容器内回环监听（不映射到宿主机），借镜像内的探活脚本从容器里探
# （脚本同时探 gateway 与 worker，任一失败退出码非 0）
if docker exec doc-view-allinone python /app/healthcheck.py >/dev/null 2>&1; then
    echo -e "  容器内 worker /api/v1/health: ${GREEN}200 OK${NC}"
else
    echo -e "  容器内 worker /api/v1/health: ${YELLOW}无响应${NC}"
fi

echo -e "\n${BLUE}========================================${NC}\n"
