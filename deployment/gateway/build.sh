#!/bin/bash

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# ============================================
# 项目配置
# ============================================
# PROJECT_NAME: 项目名称，也是 /data/service 目录下的唯一目录名
#              用于构建时命名 Docker builder (如 doc-view-gateway-builder)
#              一般与 SERVICE_NAME 保持相同
PROJECT_NAME="doc-view-gateway"

# SERVICE_NAME: Docker 服务启动后的容器名称
#              也是远程服务器上的部署目录名: /data/service/SERVICE_NAME
#              一般与 PROJECT_NAME 保持相同
SERVICE_NAME="doc-view-gateway"

# IMAGE_NAME: Docker 镜像名称
#             用于构建和标识 Docker 镜像
#             一般与项目名保持相同
IMAGE_NAME="doc-view-gateway"

# IMAGE_VERSION: Docker 镜像版本号
#                可通过环境变量传入，默认值 1.0.0
#                完整镜像名: IMAGE_NAME:IMAGE_VERSION-PLATFORM (如 doc-view-gateway:1.0.0-amd64)
IMAGE_VERSION="${IMAGE_VERSION:-1.0.0}"

# BINARY_FILE: 编译后的 Rust 二进制文件路径
#              用于 Docker 镜像构建时拷贝到容器中
BINARY_FILE="target/release/doc-view-gateway"

# COMPOSE_SERVICE: docker-compose.yml 中定义的服务名称
#                  用于 docker compose 命令操作服务
#                  与 docker-compose.yml 中的服务名保持一致
COMPOSE_SERVICE="doc-view-gateway"

# COMPOSE_NETWORK: Docker 网络名称
#                  服务使用的 Docker 网络名
#                  多个服务可以通过同一网络互相通信
COMPOSE_NETWORK="docview-shared"

# SERVICE_PORT: 服务监听的端口号
#               容器内部服务端口，也是对外映射的端口
#               格式: "外部端口:内部端口" 在 docker-compose.yml 中配置
SERVICE_PORT="8092"

# 脚本目录（本部署包位于仓库根 deployment/，子项目源码在仓库的 doc-view-gateway/）
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)/doc-view-gateway"
cd "$PROJECT_DIR"

# 默认平台：amd64（云服务器为 AMD64；需要时用 -p arm64 / -p local 覆盖）
PLATFORM="linux/amd64"
PLATFORM_LABEL="AMD64 (Intel/AMD CPU)"

# 帮助信息
show_help() {
    echo "用法: $0 [选项]"
    echo ""
    echo "选项:"
    echo "  -p, --platform <平台>    指定构建平台 (amd64/arm64/local)"
    echo "  -s, --skip-build        跳过 cargo build（假设已执行编译）"
    echo "  -h, --help              显示帮助信息"
    echo ""
    echo "平台说明:"
    echo "  amd64   - 适用于 Intel/AMD CPU 的 Linux 服务器 (x86_64)"
    echo "  arm64   - 适用于 ARM CPU 的服务器 (Apple Silicon/ARM服务器)"
    echo "  local   - 使用本地 Docker 默认平台"
    echo ""
    echo "示例:"
    echo "  $0                    # 默认构建 amd64 平台（云服务器），先编译再构建镜像"
    echo "  $0 -p arm64           # 构建 ARM64 平台"
    echo "  $0 --skip-build       # 跳过 cargo build"
}

# 解析命令行参数
SKIP_BUILD=false
while [[ $# -gt 0 ]]; do
    case $1 in
        -p|--platform)
            case "$2" in
                amd64)
                    PLATFORM="linux/amd64"
                    PLATFORM_LABEL="AMD64 (Intel/AMD CPU)"
                    shift 2
                    ;;
                arm64)
                    PLATFORM="linux/arm64"
                    PLATFORM_LABEL="ARM64 (Apple Silicon/ARM)"
                    shift 2
                    ;;
                local)
                    PLATFORM=""
                    PLATFORM_LABEL="本地平台"
                    shift 2
                    ;;
                -h|--help)
                    show_help
                    exit 0
                    ;;
                *)
                    echo -e "${RED}错误: 未知平台 '$2'${NC}"
                    show_help
                    exit 1
                    ;;
            esac
            ;;
        -s|--skip-build)
            SKIP_BUILD=true
            shift
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            echo -e "${RED}错误: 未知参数 '$1'${NC}"
            show_help
            exit 1
            ;;
    esac
done

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Doc View Gateway Docker 构建脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

# 检查 Docker 是否安装
if ! command -v docker &> /dev/null; then
    echo -e "${RED}错误: Docker 未安装${NC}"
    echo -e "${YELLOW}请先安装 Docker: https://www.docker.com/${NC}"
    exit 1
fi

# 检查 docker-compose 是否安装
if ! command -v docker-compose &> /dev/null && ! docker compose version &> /dev/null; then
    echo -e "${RED}错误: docker-compose 未安装${NC}"
    echo -e "${YELLOW}请先安装 docker-compose${NC}"
    exit 1
fi

# Rust 编译步骤（除非指定跳过）
if [ "$SKIP_BUILD" = false ]; then
    echo -e "${YELLOW}正在执行 Rust 编译...${NC}\n"
    echo -e "${CYAN}执行 cargo build --release...${NC}"
    cargo build --release
    if [ $? -ne 0 ]; then
        echo -e "${RED}Rust 编译失败${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ Rust 编译完成${NC}\n"
else
    echo -e "${YELLOW}跳过编译步骤（使用已存在的构建产物）${NC}\n"
fi

# 检查二进制文件是否存在
if [ ! -f "$BINARY_FILE" ]; then
    echo -e "${RED}错误: 找不到二进制文件: $BINARY_FILE${NC}"
    echo -e "${YELLOW}请先执行 cargo build --release 或去掉 --skip-build 参数${NC}"
    exit 1
fi

echo -e "${YELLOW}构建 Docker 镜像...${NC}"

# 镜像配置（从 .project-config 加载）
# IMAGE_NAME 已在配置文件中定义

# 根据平台生成镜像 tag 后缀和构建方式
USE_BUILDX=false  # 默认使用 docker build（local 模式）
if [ -z "$PLATFORM" ]; then
    # local 模式：使用原生 docker build（更快）
    LOCAL_ARCH=$(uname -m)
    case "$LOCAL_ARCH" in
        x86_64)
            PLATFORM_LABEL="本地平台 (AMD64)"
            PLATFORM_TAG="-amd64"
            PLATFORM="linux/amd64"  # 设置用于信息显示
            ;;
        arm64|aarch64)
            PLATFORM_LABEL="本地平台 (ARM64)"
            PLATFORM_TAG="-arm64"
            PLATFORM="linux/arm64"  # 设置用于信息显示
            ;;
        *)
            echo -e "${RED}未知架构: ${LOCAL_ARCH}${NC}"
            exit 1
            ;;
    esac
    FULL_IMAGE_NAME="${IMAGE_NAME}:${IMAGE_VERSION:-1.0.0}${PLATFORM_TAG}"
    echo -e "${CYAN}本地构建模式（使用原生 docker build，速度更快）${NC}"
    echo -e "${CYAN}自动检测到本机架构: ${LOCAL_ARCH}${NC}"
else
    # 跨平台模式：使用 buildx
    USE_BUILDX=true
    case "$PLATFORM" in
        linux/amd64)
            PLATFORM_TAG="-amd64"
            ;;
        linux/arm64)
            PLATFORM_TAG="-arm64"
            ;;
    esac
    FULL_IMAGE_NAME="${IMAGE_NAME}:${IMAGE_VERSION:-1.0.0}${PLATFORM_TAG}"
fi

echo -e "${YELLOW}构建平台: ${CYAN}${PLATFORM_LABEL}${NC}\n"

# 构建 Docker 镜像
if [ "$USE_BUILDX" = false ]; then
    # local 模式：使用原生 docker build（更快）
    echo -e "${CYAN}使用原生 docker build 构建...${NC}"
    docker build -t "${FULL_IMAGE_NAME}" \
        -f "${PROJECT_DIR}/Dockerfile" \
        "${PROJECT_DIR}"
else
    # 跨平台模式：使用 buildx
    echo -e "${CYAN}使用 buildx 构建 ${PLATFORM} 平台镜像...${NC}"

    # 确保 buildx builder 存在（移除可能卡住的 inspect）
    docker buildx create --use --name ${PROJECT_NAME}-builder 2>/dev/null || true
    docker buildx use ${PROJECT_NAME}-builder 2>/dev/null || true

    # 构建并加载到本地镜像（添加 --progress=tty 显示详细日志）
    docker buildx build --platform "${PLATFORM}" -t "${FULL_IMAGE_NAME}" \
        -f "${PROJECT_DIR}/Dockerfile" \
        "${PROJECT_DIR}" --load --progress=tty
fi

if [ $? -ne 0 ]; then
    echo -e "${RED}错误: Docker build 失败${NC}"
    exit 1
fi
echo -e "${GREEN}✓ Docker 镜像构建完成${NC}\n"

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}  Docker 构建成功！${NC}"
echo -e "${GREEN}========================================${NC}\n"

echo -e "构建完成的内容："
echo -e "  1. Rust 二进制文件: ${YELLOW}${BINARY_FILE}${NC}"
echo -e "  2. Docker 镜像: ${YELLOW}${FULL_IMAGE_NAME}${NC}"
echo -e "  3. 目标平台: ${YELLOW}${PLATFORM_LABEL}${NC}"
echo -e ""

echo -e "下一步操作:"
echo -e "  启动服务: ${YELLOW}./start.sh${NC}"
echo -e "  查看镜像: ${YELLOW}docker images | grep ${PROJECT_NAME}${NC}"
echo -e "  查看状态: ${YELLOW}./status.sh${NC}\n"