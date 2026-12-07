#!/bin/bash

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# 脚本目录
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# 加载本地覆盖配置（可选）
if [ -f .env ]; then
    . .env
fi
DATA_DIR="${MYSQL_DATA_DIR:-./data}"

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  MySQL 启动脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 检查是否已有同名但非本编排管理的容器（存量服务器手工 docker run 的旧容器）
if docker inspect mysql > /dev/null 2>&1; then
    COMPOSE_PROJECT="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' mysql 2>/dev/null)"
    if [ "$COMPOSE_PROJECT" != "mysql" ]; then
        echo -e "${RED}错误: 已存在非本编排管理的 mysql 容器（多半是早期手工 docker run 创建的）${NC}"
        echo -e "${YELLOW}迁移步骤（数据不会丢）:${NC}"
        echo -e "  1. docker rm -f mysql                # 只删容器，数据卷保留"
        echo -e "  2. cp .env.example .env 并把 MYSQL_DATA_DIR 指向旧数据卷（如 /data/soft/mysql/data）"
        echo -e "  3. 重新执行本脚本${NC}"
        exit 1
    fi
fi

# 首次初始化 SQL（可选）：把建库/建表 SQL 放到 init/ 下（仅数据目录为空时执行）
if ! ls init/*.sql > /dev/null 2>&1; then
    echo -e "${YELLOW}提示: init/ 下没有 SQL，首次初始化将只建空库 magic_doc_view${NC}\n"
fi

# 首次初始化提示
if [ -z "$(ls -A "$DATA_DIR" 2>/dev/null)" ]; then
    echo -e "${CYAN}数据目录为空，首次启动将执行 init/ 初始化 SQL 自动建库${NC}\n"
fi

# 启动服务
echo -e "${YELLOW}启动 MySQL (${DATA_DIR})...${NC}"
docker compose up -d
if [ $? -ne 0 ]; then
    echo -e "${RED}错误: 启动失败，最近日志:${NC}"
    docker compose logs --tail=20
    exit 1
fi

# 等待健康检查通过（首次初始化灌初始化 SQL 会比较久，放宽到 120s）
echo -e "${YELLOW}等待健康检查...${NC}"
try=0
while [ "$try" -lt 120 ]; do
    HEALTH="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' mysql 2>/dev/null)"
    if [ "$HEALTH" = "healthy" ]; then
        echo -e "${GREEN}✓ MySQL 已就绪${NC}\n"
        echo -e "${GREEN}========================================${NC}"
        echo -e "${GREEN}  MySQL 启动完成！${NC}"
        echo -e "${GREEN}========================================${NC}\n"
        echo -e "连接信息: ${BLUE}mysql -h127.0.0.1 -P${MYSQL_PORT:-3306} -uroot -p${NC}（密码见 .env / config）"
        echo -e "查看日志: ${YELLOW}docker compose logs -f${NC}"
        echo -e "停止服务: ${YELLOW}./stop.sh${NC}\n"
        exit 0
    fi
    sleep 1
    try=$((try + 1))
done

echo -e "${RED}错误: 120s 内未就绪，最近日志:${NC}"
docker compose logs --tail=30
exit 1
