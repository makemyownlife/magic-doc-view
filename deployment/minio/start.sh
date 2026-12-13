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
DATA_DIR="${MINIO_DATA_DIR:-./data}"

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  MinIO 启动脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 检查是否已有同名但非本编排管理的容器（存量服务器手工 docker run / 别的编排目录创建的）
# 判定看 compose 的 working_dir 标签：项目名同为 "minio" 的容器可能来自别的目录，
# 只比项目名会把别人的容器误当成本包的而直接重建（数据卷会被换掉）
if docker inspect minio > /dev/null 2>&1; then
    COMPOSE_WORKDIR="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' minio 2>/dev/null)"
    if [ "$COMPOSE_WORKDIR" != "$SCRIPT_DIR" ]; then
        echo -e "${RED}错误: 已存在非本编排管理的 minio 容器（compose 工作目录：${COMPOSE_WORKDIR:-无标签，多半是手工 docker run}）${NC}"
        echo -e "${YELLOW}迁移步骤（数据不会丢）:${NC}"
        echo -e "  1. docker rm -f minio                # 只删容器，数据卷保留"
        echo -e "  2. cp .env.example .env 并把 MINIO_DATA_DIR 指向旧数据卷（如 /data/soft/minio/data）"
        echo -e "  3. 重新执行本脚本${NC}"
        exit 1
    fi
fi

# 首次启动提示：root 账号密码在数据目录为空时写入
if [ -z "$(ls -A "$DATA_DIR" 2>/dev/null)" ]; then
    echo -e "${CYAN}数据目录为空，首次启动将用 .env 里的 MINIO_ROOT_USER/MINIO_ROOT_PASSWORD 初始化${NC}\n"
fi

# 启动服务
echo -e "${YELLOW}启动 MinIO (${DATA_DIR})...${NC}"
docker compose up -d
if [ $? -ne 0 ]; then
    echo -e "${RED}错误: 启动失败，最近日志:${NC}"
    docker compose logs --tail=20
    exit 1
fi

# 等待健康检查通过（冷启动拉镜像会久一点，放宽到 120s）
echo -e "${YELLOW}等待健康检查...${NC}"
try=0
while [ "$try" -lt 120 ]; do
    HEALTH="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' minio 2>/dev/null)"
    if [ "$HEALTH" = "healthy" ]; then
        echo -e "${GREEN}✓ MinIO 已就绪${NC}\n"
        echo -e "${GREEN}========================================${NC}"
        echo -e "${GREEN}  MinIO 启动完成！${NC}"
        echo -e "${GREEN}========================================${NC}\n"
        echo -e "S3 端点: ${BLUE}http://127.0.0.1:${MINIO_PORT:-9000}${NC}"
        echo -e "控制台:   ${BLUE}http://127.0.0.1:${MINIO_CONSOLE_PORT:-9001}${NC}（账号见 .env）"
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
