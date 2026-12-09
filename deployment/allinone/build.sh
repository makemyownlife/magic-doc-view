#!/bin/bash

# allinone 镜像构建脚本（gateway + worker 打进同一个镜像）
#
# 构建上下文是仓库根（需要 gateway/ 与 worker/ 两个源码目录），
# Dockerfile 在 deployment/allinone/ 下。

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

IMAGE_NAME="doc-view-allinone"
IMAGE_VERSION="${IMAGE_VERSION:-1.0.0}"

# 脚本目录（本部署包位于仓库根 deployment/allinone/）
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

# 默认平台：本机架构（本地构建验证快；发布云服务器 AMD64 镜像时显式 -p amd64）
PLATFORM=""
case "$(uname -m)" in
    x86_64) PLATFORM_TAG="-amd64" ;;
    arm64|aarch64) PLATFORM_TAG="-arm64" ;;
esac

SAVE_TAR=""
OUTPUT_DIR="${OUTPUT_DIR:-$SCRIPT_DIR}"

show_help() {
    echo "用法: $0 [选项]"
    echo ""
    echo "选项:"
    echo "  -p, --platform <平台>    指定构建平台 (amd64/arm64/local，默认本机架构)"
    echo "  -s, --save               构建后导出镜像 tar（离线交付用）"
    echo "  -h, --help              显示帮助信息"
}

while [[ $# -gt 0 ]]; do
    case $1 in
        -p|--platform)
            case "$2" in
                amd64) PLATFORM="linux/amd64"; PLATFORM_TAG="-amd64" ;;
                arm64) PLATFORM="linux/arm64"; PLATFORM_TAG="-arm64" ;;
                local)
                    PLATFORM=""
                    case "$(uname -m)" in
                        x86_64) PLATFORM_TAG="-amd64" ;;
                        arm64|aarch64) PLATFORM_TAG="-arm64" ;;
                    esac
                    ;;
                *) echo -e "${RED}错误: 未知平台 '$2'${NC}"; show_help; exit 1 ;;
            esac
            shift 2
            ;;
        -s|--save) SAVE_TAR=1; shift ;;
        -h|--help) show_help; exit 0 ;;
        *) echo -e "${RED}错误: 未知参数 '$1'${NC}"; show_help; exit 1 ;;
    esac
done

PLATFORM_TAG="${PLATFORM_TAG:--amd64}"
FULL_IMAGE_NAME="${IMAGE_NAME}:${IMAGE_VERSION}${PLATFORM_TAG}"

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Doc View AllInOne 镜像构建脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

if ! command -v docker &> /dev/null; then
    echo -e "${RED}错误: Docker 未安装${NC}"
    exit 1
fi

echo -e "${YELLOW}构建 Docker 镜像: ${CYAN}${FULL_IMAGE_NAME}${NC}"
echo -e "${YELLOW}构建上下文: ${CYAN}${REPO_ROOT}${NC}\n"

if [ -z "$PLATFORM" ]; then
    docker build -t "${FULL_IMAGE_NAME}" -f "${SCRIPT_DIR}/Dockerfile" "${REPO_ROOT}"
else
    docker buildx create --use --name ${IMAGE_NAME}-builder 2>/dev/null || true
    docker buildx use ${IMAGE_NAME}-builder 2>/dev/null || true
    docker buildx build --platform "${PLATFORM}" -t "${FULL_IMAGE_NAME}" \
        -f "${SCRIPT_DIR}/Dockerfile" "${REPO_ROOT}" --load --progress=tty
fi

if [ $? -ne 0 ]; then
    echo -e "${RED}错误: Docker build 失败${NC}"
    exit 1
fi

if [ -n "$SAVE_TAR" ]; then
    TAR_PATH="${OUTPUT_DIR}/${FULL_IMAGE_NAME}.tar"
    echo -e "\n${YELLOW}导出镜像 tar: ${CYAN}${TAR_PATH}${NC}"
    docker save -o "${TAR_PATH}" "${FULL_IMAGE_NAME}"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: docker save 失败${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ 导出完成${NC}"
fi

echo -e "\n${GREEN}========================================${NC}"
echo -e "${GREEN}  Docker 构建成功: ${FULL_IMAGE_NAME}${NC}"
echo -e "${GREEN}========================================${NC}\n"
echo -e "下一步操作:"
echo -e "  启动服务: ${YELLOW}./start.sh${NC}"
echo -e "  查看状态: ${YELLOW}./status.sh${NC}\n"
