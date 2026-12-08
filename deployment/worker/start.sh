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
echo -e "${BLUE}  Doc View Worker 启动脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 检查配置文件是否存在
echo -e "${YELLOW}检查配置文件...${NC}"
if [ ! -f "config/config.yaml" ]; then
    echo -e "${RED}错误: config/config.yaml 不存在${NC}"
    echo -e "${YELLOW}提示: 请先创建配置文件${NC}"
    exit 1
fi

echo -e "${GREEN}✓ 配置文件检查通过${NC}\n"

# 创建必要的目录
echo -e "${YELLOW}创建必要的目录...${NC}"
mkdir -p logs tmp tmp/preview
echo -e "${GREEN}✓ 目录创建完成${NC}\n"

# 检查是否已有运行中的容器（只统计 running；created/exited 走正常启动路径）
RUNNING=$(docker compose ps -q --status running 2>/dev/null | wc -l | tr -d ' ')
if [ "$RUNNING" -gt 0 ]; then
    echo -e "${YELLOW}检测到已有运行中的容器${NC}"
    read -p "是否要重启容器? (y/n): " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        echo -e "${YELLOW}重启容器...${NC}"
        docker compose restart
        echo -e "${GREEN}✓ 容器重启完成${NC}"
        exit 0
    else
        echo -e "${YELLOW}启动操作已取消${NC}"
        exit 0
    fi
fi

# 启动服务（Docker Desktop 偶发网络/挂载瞬时抖动，失败自动重试一次）
echo -e "${YELLOW}启动 Doc View Worker 服务...${NC}"
if ! docker compose up -d; then
    echo -e "${YELLOW}启动失败，3 秒后重试一次...${NC}"
    sleep 3
    if ! docker compose up -d; then
        echo -e "${RED}错误: 容器启动失败，可执行 ./log.sh 查看历史日志${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ 重试成功${NC}"
fi

# 等待启动并确认容器真的在运行
echo -e "${YELLOW}等待服务启动...${NC}"
sleep 3
STATE=$(docker inspect doc-view-worker --format '{{.State.Status}}' 2>/dev/null || echo "missing")
if [ "$STATE" != "running" ]; then
    echo -e "${RED}错误: 容器状态为 ${STATE}（预期 running），最近日志：${NC}"
    docker logs --tail 30 doc-view-worker 2>&1
    exit 1
fi

# 启动即打印最近日志，直接确认 Redis 连接与消费循环是否正常
echo -e "${YELLOW}最近日志：${NC}"
docker logs --tail 30 doc-view-worker 2>&1

echo -e "\n${GREEN}========================================${NC}"
echo -e "${GREEN}  Doc View Worker 启动完成！${NC}"
echo -e "${GREEN}========================================${NC}\n"

echo -e "容器名:   ${BLUE}doc-view-worker${NC}"
echo -e "查看任务: ${YELLOW}docker exec -it doc-view-worker sh${NC}"
echo -e "查看日志: ${YELLOW}docker compose logs -f${NC}"
echo -e "停止服务: ${YELLOW}./stop.sh${NC}"
echo -e "重启服务: ${YELLOW}./restart.sh${NC}\n"
