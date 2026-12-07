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

# 加载本地覆盖配置（可选）
if [ -f .env ]; then
    . .env
fi

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Redis 启动脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 检查是否已有同名但非本编排管理的容器（存量服务器手工 docker run 的旧容器）
if docker inspect my-redis > /dev/null 2>&1; then
    COMPOSE_PROJECT="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' my-redis 2>/dev/null)"
    if [ "$COMPOSE_PROJECT" != "redis" ]; then
        echo -e "${RED}错误: 已存在非本编排管理的 my-redis 容器（多半是早期手工 docker run 创建的）${NC}"
        echo -e "${YELLOW}迁移步骤:${NC}"
        echo -e "  1. docker rm -f my-redis             # 只删容器；若旧容器未挂数据卷，切换后会丢失缓存数据"
        echo -e "  2. 重新执行本脚本（密码需与 gateway/worker 配置一致，默认 123456）${NC}"
        echo -e "${YELLOW}提示: Redis 只存 token / 会话等缓存数据，丢失影响是用户需重新登录${NC}"
        exit 1
    fi
fi

# 启动服务
echo -e "${YELLOW}启动 Redis (${REDIS_DATA_DIR:-./data})...${NC}"
docker compose up -d
if [ $? -ne 0 ]; then
    echo -e "${RED}错误: 启动失败，最近日志:${NC}"
    docker compose logs --tail=20
    exit 1
fi

# 等待健康检查通过
echo -e "${YELLOW}等待健康检查...${NC}"
try=0
while [ "$try" -lt 30 ]; do
    HEALTH="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' my-redis 2>/dev/null)"
    if [ "$HEALTH" = "healthy" ]; then
        echo -e "${GREEN}✓ Redis 已就绪${NC}\n"
        echo -e "${GREEN}========================================${NC}"
        echo -e "${GREEN}  Redis 启动完成！${NC}"
        echo -e "${GREEN}========================================${NC}\n"
        echo -e "连接验证: ${YELLOW}docker exec -it my-redis redis-cli -a ${REDIS_PASSWORD:-123456} ping${NC}"
        echo -e "查看日志: ${YELLOW}docker compose logs -f${NC}"
        echo -e "停止服务: ${YELLOW}./stop.sh${NC}\n"
        exit 0
    fi
    sleep 1
    try=$((try + 1))
done

echo -e "${RED}错误: 30s 内未就绪，最近日志:${NC}"
docker compose logs --tail=30
exit 1
