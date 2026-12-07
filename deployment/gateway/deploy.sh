#!/bin/bash

# ============================================
# Douyin Assistant Gateway 远程部署脚本
# ============================================

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# ============================================
# SSH 密钥认证配置（首次使用前请先配置）
# ============================================
# 此脚本使用 SSH 密钥认证，无需 sshpass 和密码输入
#
# 快速配置（任选一种方式）：
#
# 方式 1: 使用 ssh-copy-id（推荐）
#   ssh-copy-id root@114.132.235.42
#
# 方式 2: 手动复制公钥
#   cat ~/.ssh/id_rsa.pub | ssh root@114.132.235.42 'cat >> ~/.ssh/authorized_keys'
#
# 方式 3: 最稳妥的手动方式
#   # 1. 查看本地公钥
#   cat ~/.ssh/id_rsa.pub
#
#   # 2. 登录到服务器（需要输入密码）
#   ssh root@114.132.235.42
#
#   # 3. 在服务器上执行
#   mkdir -p ~/.ssh
#   chmod 700 ~/.ssh
#   echo "粘贴你的公钥内容" >> ~/.ssh/authorized_keys
#   chmod 600 ~/.ssh/authorized_keys
#   exit
#
#   # 4. 测试（应该不需要密码了）
#   ssh root@114.132.235.42
#
# 注意事项：
#   - 如果本地没有 SSH 密钥，先执行: ssh-keygen -t rsa -b 4096
#   - SSH 密钥认证比密码认证更安全、更方便
#   - 配置后无需每次输入密码，便于自动化部署
# ============================================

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

# 远程部署配置
CLOUD_SSH_HOST="114.132.235.42"
CLOUD_SSH_PORT="22"
CLOUD_SSH_USER="root"
CLOUD_STATIC_DIR="/data/service/static/docker"
CLOUD_SERVICE_DIR="/data/service"

# 脚本目录（本部署包位于仓库根 deployment/，子项目源码在仓库的 doc-view-gateway/）
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)/doc-view-gateway"
cd "$PROJECT_DIR"

# ============================================
# 使用说明
# ============================================
#
# 1. 命令行参数支持
#    ./deploy.sh -p amd64   # 部署到 AMD64 服务器
#    ./deploy.sh -p arm64   # 部署到 ARM64 服务器
#    ./deploy.sh -h         # 查看帮助
#
# 2. 支持手工配置
#    # 直接修改脚本中的变量
#    DEPLOY_PLATFORM="arm64"  # 或 "arm64"
#
# 3. 显示部署配置信息
#    - 目标服务器
#    - 部署平台
#    - 镜像名称
#    - 远程目录
#
# 使用方式对照表:
# ┌──────────┬────────────────────────────┬──────────────────────┐
# │   方式   │            命令            │         说明         │
# ├──────────┼────────────────────────────┼──────────────────────┤
# │ 默认     │ ./deploy.sh                │ 使用脚本中的默认配置 │
# ├──────────┼────────────────────────────┼──────────────────────┤
# │ 命令行   │ ./deploy.sh -p arm64       │ 指定平台             │
# ├──────────┼────────────────────────────┼──────────────────────┤
# │ 手工配置 │ 修改脚本中 DEPLOY_PLATFORM │ 永久改变默认值       │
# └──────────┴────────────────────────────┴──────────────────────┘
# ============================================

# ============================================
# 命令行参数解析
# ============================================

# 默认平台（可在此处手工修改；云服务器为 AMD64）
DEPLOY_PLATFORM="amd64"

# 默认部署模式
DEPLOY_MODE=""  # full: 完整发布, restart: 仅重启

show_help() {
    echo "用法: $0 [选项]"
    echo ""
    echo "选项:"
    echo "  -m, --mode <模式>       指定部署模式 (full/image/restart)"
    echo "  -p, --platform <平台>   指定部署平台 (amd64/arm64)"
    echo "  -h, --help              显示帮助信息"
    echo ""
    echo "模式说明:"
    echo "  full     - 完整发布（上传镜像+配置+重启）"
    echo "            1. 检查本地镜像"
    echo "            2. 上传镜像到服务器"
    echo "            3. 上传配置文件和脚本"
    echo "            4. 重启服务"
    echo ""
    echo "  image    - 仅更新镜像（快速模式）"
    echo "            1. 检查本地镜像"
    echo "            2. 上传镜像到服务器"
    echo "            3. 重启服务"
    echo "            适用：只更新了代码，配置未变"
    echo ""
    echo "  restart  - 仅重启服务（极速模式）"
    echo "            跳过所有上传，直接重启"
    echo "            适用：仅需要重启服务"
    echo ""
    echo "平台说明:"
    echo "  amd64   - 适用于 Intel/AMD CPU 的 Linux 服务器"
    echo "  arm64   - 适用于 ARM CPU 的服务器 (Apple Silicon/ARM服务器)"
    echo ""
    echo "示例:"
    echo "  $0                        # 交互式选择模式"
    echo "  $0 -m full                # 完整发布"
    echo "  $0 -m image               # 仅更新镜像"
    echo "  $0 -m restart             # 仅重启服务"
    echo "  $0 -p amd64               # 部署到 AMD64 服务器"
    echo "  $0 -m image -p arm64      # 在 ARM64 上更新镜像"
    echo ""
    echo "手工配置:"
    echo "  直接修改脚本中的 DEPLOY_PLATFORM 变量"
}

# 解析命令行参数
while [[ $# -gt 0 ]]; do
    case $1 in
        -m|--mode)
            case "$2" in
                full)
                    DEPLOY_MODE="full"
                    shift 2
                    ;;
                image)
                    DEPLOY_MODE="image"
                    shift 2
                    ;;
                restart)
                    DEPLOY_MODE="restart"
                    shift 2
                    ;;
                *)
                    echo -e "${RED}错误: 未知模式 '$2'${NC}"
                    show_help
                    exit 1
                    ;;
            esac
            ;;
        -p|--platform)
            case "$2" in
                amd64)
                    DEPLOY_PLATFORM="amd64"
                    shift 2
                    ;;
                arm64)
                    DEPLOY_PLATFORM="arm64"
                    shift 2
                    ;;
                *)
                    echo -e "${RED}错误: 未知平台 '$2'${NC}"
                    show_help
                    exit 1
                    ;;
            esac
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

# 如果没有指定模式，交互式选择
if [ -z "$DEPLOY_MODE" ]; then
    echo ""
    echo -e "${YELLOW}请选择部署模式:${NC}"
    echo -e "  ${GREEN}1${NC}) ${CYAN}完整发布${NC}    - 上传镜像+配置+重启"
    echo -e "  ${GREEN}2${NC}) ${CYAN}仅更新镜像${NC}  - 上传镜像+重启（配置不变）"
    echo -e "  ${GREEN}3${NC}) ${CYAN}仅重启${NC}      - 跳过上传，直接重启"
    echo ""
    read -p "请输入选项 [1-3] (默认: 1): " mode_choice

    case "${mode_choice:-1}" in
        1)
            DEPLOY_MODE="full"
            ;;
        2)
            DEPLOY_MODE="image"
            ;;
        3)
            DEPLOY_MODE="restart"
            ;;
        *)
            echo -e "${RED}无效选项，使用默认值（完整发布）${NC}"
            DEPLOY_MODE="full"
            ;;
    esac
    echo ""
fi

# 根据平台设置变量
PLATFORM_TAG=""
PLATFORM_LABEL=""
case "$DEPLOY_PLATFORM" in
    amd64)
        PLATFORM_TAG="-amd64"
        PLATFORM="linux/amd64"
        PLATFORM_LABEL="AMD64 (Intel/AMD CPU)"
        ;;
    arm64)
        PLATFORM_TAG="-arm64"
        PLATFORM="linux/arm64"
        PLATFORM_LABEL="ARM64 (Apple Silicon/ARM)"
        ;;
esac

FULL_IMAGE_NAME="${IMAGE_NAME}:${IMAGE_VERSION}${PLATFORM_TAG}"
REMOTE_IMAGE_PATH="${CLOUD_STATIC_DIR}/${IMAGE_NAME}/${FULL_IMAGE_NAME}.tar"

# ============================================
# 脚本目录
# ============================================
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)/doc-view-gateway"
cd "$PROJECT_DIR"

# ============================================
# 辅助函数
# ============================================

# 检查 SSH 连接
check_ssh_connection() {
    echo -e "${YELLOW}检查 SSH 连接...${NC}"
    ssh -o StrictHostKeyChecking=no -o ConnectTimeout=10 \
        -p "${CLOUD_SSH_PORT}" "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}" "echo 'SSH connection OK'" 2>/dev/null
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 无法连接到云服务器 ${CLOUD_SSH_HOST}:${CLOUD_SSH_PORT}${NC}"
        echo -e "${YELLOW}提示: 请确保已配置 SSH 密钥认证${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ SSH 连接成功${NC}"
}

# 远程执行命令
remote_exec() {
    ssh -o StrictHostKeyChecking=no \
        -p "${CLOUD_SSH_PORT}" "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}" "$1"
}

# 远程上传文件
remote_copy() {
    scp -o StrictHostKeyChecking=no \
        -P "${CLOUD_SSH_PORT}" "$1" "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}:$2"
}

# 远程拷贝目录（如果目标不存在则拷贝）
remote_copy_dir_if_not_exists() {
    local src_dir="$1"
    local dest_dir="$2"
    local dir_name=$(basename "$src_dir")

    # 检查远程目标目录是否存在
    EXIST=$(remote_exec "[ -d '${dest_dir}/${dir_name}' ] && echo 'yes' || echo 'no'")

    if [ "$EXIST" == "no" ]; then
        echo -e "${YELLOW}远程目录不存在，正在拷贝 ${dir_name}...${NC}"
        scp -o StrictHostKeyChecking=no -r -P "${CLOUD_SSH_PORT}" \
            "${src_dir}" "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}:${dest_dir}/"
        echo -e "${GREEN}✓ 目录 ${dir_name} 拷贝完成${NC}"
    else
        echo -e "${GREEN}✓ 目录 ${dir_name} 已存在，跳过拷贝${NC}"
    fi
}

# ============================================
# 主流程
# ============================================

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Douyin Assistant Gateway 远程部署脚本${NC}"
echo -e "${BLUE}========================================${NC}\n"

echo -e "${CYAN}部署配置信息:${NC}"
echo -e "  目标服务器: ${YELLOW}${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}:${CLOUD_SSH_PORT}${NC}"
if [ "$DEPLOY_MODE" = "full" ]; then
    echo -e "  部署模式: ${YELLOW}完整发布${NC}"
elif [ "$DEPLOY_MODE" = "image" ]; then
    echo -e "  部署模式: ${YELLOW}仅更新镜像${NC}"
else
    echo -e "  部署模式: ${YELLOW}仅重启${NC}"
fi
echo -e "  部署平台: ${YELLOW}${PLATFORM_LABEL}${NC}"
if [ "$DEPLOY_MODE" = "full" ] || [ "$DEPLOY_MODE" = "image" ]; then
    echo -e "  镜像名称: ${YELLOW}${FULL_IMAGE_NAME}${NC}"
fi
echo -e "  远程目录: ${YELLOW}${CLOUD_SERVICE_DIR}/${IMAGE_NAME}${NC}"
echo ""

# 步骤 0: 检查必要工具
echo -e "${YELLOW}步骤 0: 检查必要工具...${NC}"
if ! command -v ssh &> /dev/null; then
    echo -e "${RED}错误: ssh 未安装${NC}"
    exit 1
fi
if ! command -v scp &> /dev/null && [ "$DEPLOY_MODE" = "full" ] || [ "$DEPLOY_MODE" = "image" ]; then
    echo -e "${RED}错误: scp 未安装${NC}"
    exit 1
fi
echo -e "${GREEN}✓ 必要工具检查通过${NC}\n"

# 根据模式执行不同流程
if [ "$DEPLOY_MODE" = "full" ]; then
    echo -e "${BLUE}========================================${NC}"
    echo -e "${BLUE}  模式: 完整发布（上传镜像+文件+重启）${NC}"
    echo -e "${BLUE}========================================${NC}\n"

    # 步骤 1: 检查本地镜像是否存在
    echo -e "${YELLOW}步骤 1/4: 检查本地 Docker 镜像...${NC}"
    echo -e "${CYAN}镜像名称: ${FULL_IMAGE_NAME}${NC}"
    docker images --format "{{.Repository}}:{{.Tag}}" | grep -q "${FULL_IMAGE_NAME}"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 镜像 ${FULL_IMAGE_NAME} 不存在${NC}"
        echo -e "${YELLOW}请先执行 ./build.sh -p ${DEPLOY_PLATFORM} 构建镜像${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ 镜像 ${FULL_IMAGE_NAME} 存在${NC}\n"

    # 步骤 2: 检查 SSH 连接并创建远程目录
    echo -e "${YELLOW}步骤 2/4: 检查 SSH 连接并准备远程目录...${NC}"
    check_ssh_connection

    # 创建远程静态目录和服务目录
    echo -e "${YELLOW}创建远程目录结构...${NC}"
    remote_exec "mkdir -p ${CLOUD_STATIC_DIR}/${IMAGE_NAME}"
    remote_exec "mkdir -p ${CLOUD_SERVICE_DIR}/${SERVICE_NAME}"
    echo -e "${GREEN}✓ 远程目录创建完成${NC}\n"

    # 步骤 3: 打包并上传镜像
    echo -e "${YELLOW}步骤 3/4: 打包并上传镜像到云端...${NC}"
    echo -e "${CYAN}正在保存镜像为 tar 文件...${NC}"
    TEMP_IMAGE_FILE="/tmp/${FULL_IMAGE_NAME//\//-}.tar"
    docker save -o "${TEMP_IMAGE_FILE}" "${FULL_IMAGE_NAME}"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 镜像保存失败${NC}"
        exit 1
fi
echo -e "${GREEN}✓ 镜像已保存到 ${TEMP_IMAGE_FILE}${NC}"

echo -e "${CYAN}正在上传镜像到云端...${NC}"
scp -o StrictHostKeyChecking=no \
    -P "${CLOUD_SSH_PORT}" "${TEMP_IMAGE_FILE}" \
    "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}:${REMOTE_IMAGE_PATH}"
if [ $? -ne 0 ]; then
    echo -e "${RED}错误: 镜像上传失败${NC}"
    rm -f "${TEMP_IMAGE_FILE}"
    exit 1
fi
echo -e "${GREEN}✓ 镜像已上传到 ${REMOTE_IMAGE_PATH}${NC}"

# 清理本地临时文件
rm -f "${TEMP_IMAGE_FILE}"

# 远程服务器加载镜像
echo -e "${CYAN}正在在云端加载镜像...${NC}"
remote_exec "docker load -i ${REMOTE_IMAGE_PATH}"
if [ $? -ne 0 ]; then
    echo -e "${RED}错误: 云端镜像加载失败${NC}"
    exit 1
fi
echo -e "${GREEN}✓ 云端镜像加载完成${NC}\n"

elif [ "$DEPLOY_MODE" = "image" ]; then
    echo -e "${BLUE}========================================${NC}"
    echo -e "${BLUE}  模式: 仅更新镜像（配置不变）${NC}"
    echo -e "${BLUE}========================================${NC}\n"

    # 步骤 1: 检查本地镜像是否存在
    echo -e "${YELLOW}步骤 1/3: 检查本地 Docker 镜像...${NC}"
    echo -e "${CYAN}镜像名称: ${FULL_IMAGE_NAME}${NC}"
    docker images --format "{{.Repository}}:{{.Tag}}" | grep -q "${FULL_IMAGE_NAME}"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 镜像 ${FULL_IMAGE_NAME} 不存在${NC}"
        echo -e "${YELLOW}请先执行 ./build.sh -p ${DEPLOY_PLATFORM} 构建镜像${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ 镜像 ${FULL_IMAGE_NAME} 存在${NC}\n"

    # 步骤 2: 检查 SSH 连接并上传镜像
    echo -e "${YELLOW}步骤 2/3: 检查 SSH 连接并上传镜像...${NC}"
    check_ssh_connection

    # 创建远程静态目录
    echo -e "${YELLOW}创建远程目录结构...${NC}"
    remote_exec "mkdir -p ${CLOUD_STATIC_DIR}/${IMAGE_NAME}"
    remote_exec "mkdir -p ${CLOUD_SERVICE_DIR}/${SERVICE_NAME}"
    echo -e "${GREEN}✓ 远程目录创建完成${NC}\n"

    # 打包并上传镜像
    echo -e "${CYAN}正在保存镜像为 tar 文件...${NC}"
    TEMP_IMAGE_FILE="/tmp/${FULL_IMAGE_NAME//\//-}.tar"
    docker save -o "${TEMP_IMAGE_FILE}" "${FULL_IMAGE_NAME}"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 镜像保存失败${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ 镜像已保存到 ${TEMP_IMAGE_FILE}${NC}"

    echo -e "${CYAN}正在上传镜像到云端...${NC}"
    scp -o StrictHostKeyChecking=no -P "${CLOUD_SSH_PORT}" \
        "${TEMP_IMAGE_FILE}" "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}:${REMOTE_IMAGE_PATH}"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 镜像上传失败${NC}"
        rm -f "${TEMP_IMAGE_FILE}"
        exit 1
    fi
    echo -e "${GREEN}✓ 镜像已上传到 ${REMOTE_IMAGE_PATH}${NC}"

    # 清理本地临时文件
    rm -f "${TEMP_IMAGE_FILE}"

    # 远程服务器加载镜像
    echo -e "${CYAN}正在在云端加载镜像...${NC}"
    remote_exec "docker load -i ${REMOTE_IMAGE_PATH}"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 云端镜像加载失败${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ 云端镜像加载完成${NC}\n"

    # 步骤 3: 重启服务
    echo -e "${YELLOW}步骤 3/3: 重启服务...${NC}\n"

else  # DEPLOY_MODE = "restart"
    echo -e "${BLUE}========================================${NC}"
    echo -e "${BLUE}  模式: 仅重启（跳过上传）${NC}"
    echo -e "${BLUE}========================================${NC}\n"

    # 步骤 1: 检查 SSH 连接
    echo -e "${YELLOW}步骤 1/1: 检查 SSH 连接并重启服务...${NC}"
    check_ssh_connection

fi  # DEPLOY_MODE 判断结束

# 公共步骤：设置部署目录和重启服务
DEPLOYMENT_DIR="${CLOUD_SERVICE_DIR}/${SERVICE_NAME}"
echo -e "${CYAN}远程目录: ${DEPLOYMENT_DIR}${NC}\n"

# 如果是 full 模式，上传文件
if [ "$DEPLOY_MODE" = "full" ]; then
    # 检查远程 deployment 目录是否存在
    EXIST=$(remote_exec "[ -d '${DEPLOYMENT_DIR}' ] && echo 'yes' || echo 'no'")

    if [ "$EXIST" == "no" ]; then
        echo -e "${YELLOW}远程 deployment 目录不存在，正在创建并拷贝...${NC}"
        # 先创建目标目录
        remote_exec "mkdir -p ${DEPLOYMENT_DIR}"
    else
        echo -e "${YELLOW}远程 deployment 目录已存在，正在更新文件...${NC}"
    fi

    # 只上传服务器需要的文件（排除运维侧脚本）
    echo -e "${CYAN}上传服务器端文件...${NC}"

    # 上传脚本文件和 docker-compose.yml
    for file in start.sh stop.sh restart.sh status.sh log.sh docker-compose.yml; do
        if [ -f "${SCRIPT_DIR}/${file}" ]; then
            echo -e "${CYAN}  上传 ${file}...${NC}"
            scp -o StrictHostKeyChecking=no -P "${CLOUD_SSH_PORT}" \
                "${SCRIPT_DIR}/${file}" "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}:${DEPLOYMENT_DIR}/"
            if [ $? -ne 0 ]; then
                echo -e "${RED}错误: 上传 ${file} 失败${NC}"
                exit 1
            fi
        else
            echo -e "${YELLOW}警告: ${file} 不存在，跳过${NC}"
        fi
    done

    # 上传 config 目录
    if [ -d "${SCRIPT_DIR}/config" ]; then
        echo -e "${CYAN}  上传 config/ 目录...${NC}"
        scp -o StrictHostKeyChecking=no -r -P "${CLOUD_SSH_PORT}" \
            "${SCRIPT_DIR}/config" "${CLOUD_SSH_USER}@${CLOUD_SSH_HOST}:${DEPLOYMENT_DIR}/"
        if [ $? -ne 0 ]; then
            echo -e "${RED}错误: 上传 config 目录失败${NC}"
            exit 1
        fi
    else
        echo -e "${YELLOW}警告: config 目录不存在，跳过${NC}"
    fi

    echo -e "${GREEN}✓ deployment 文件上传完成${NC}\n"

    # 创建必要的目录结构
    echo -e "${CYAN}创建 config 和 logs 目录...${NC}"
    remote_exec "cd ${DEPLOYMENT_DIR} && mkdir -p config logs"
    if [ $? -ne 0 ]; then
        echo -e "${RED}错误: 目录结构创建失败${NC}"
        exit 1
    fi
    echo -e "${GREEN}✓ 目录结构创建完成${NC}\n"
fi

# 在远程服务器执行 restart 脚本
echo -e "${YELLOW}在云端执行 restart 脚本...${NC}"
echo -e "${CYAN}远程执行: ${DEPLOYMENT_DIR}/restart.sh${NC}"

# 执行远程 restart 脚本
RESULT=$(remote_exec "cd ${DEPLOYMENT_DIR} && chmod +x *.sh && ./restart.sh 2>&1")
RESTART_EXIT_CODE=$?

echo "$RESULT"
echo ""

if [ $RESTART_EXIT_CODE -ne 0 ]; then
    echo -e "${RED}错误: 云端服务启动失败${NC}"
    exit 1
fi

echo -e "${GREEN}✓ 云端服务启动完成${NC}\n"

# 最终信息
echo -e "${GREEN}========================================${NC}"
if [ "$DEPLOY_MODE" = "full" ]; then
    echo -e "${GREEN}  远程部署完成！${NC}"
elif [ "$DEPLOY_MODE" = "image" ]; then
    echo -e "${GREEN}  镜像更新完成！${NC}"
else
    echo -e "${GREEN}  服务重启完成！${NC}"
fi
echo -e "${GREEN}========================================${NC}\n"

echo -e "操作信息:"
echo -e "  云服务器: ${CYAN}${CLOUD_SSH_HOST}:${CLOUD_SSH_PORT}${NC}"
echo -e "  服务名称: ${CYAN}${SERVICE_NAME}${NC}"
if [ "$DEPLOY_MODE" = "full" ] || [ "$DEPLOY_MODE" = "image" ]; then
    echo -e "  镜像版本: ${CYAN}${FULL_IMAGE_NAME}${NC}"
fi
echo -e "  远程目录: ${CYAN}${CLOUD_SERVICE_DIR}/${SERVICE_NAME}${NC}"
echo -e ""
echo -e "远程服务管理:"
echo -e "  查看状态: ssh ${CLOUD_SSH_USER}@${CLOUD_SSH_HOST} \"cd ${DEPLOYMENT_DIR} && ./status.sh\""
echo -e "  查看日志: ssh ${CLOUD_SSH_USER}@${CLOUD_SSH_HOST} \"docker logs -f ${SERVICE_NAME}\""
echo -e "  重启服务: ssh ${CLOUD_SSH_USER}@${CLOUD_SSH_HOST} \"cd ${DEPLOYMENT_DIR} && ./restart.sh\""
echo -e "  停止服务: ssh ${CLOUD_SSH_USER}@${CLOUD_SSH_HOST} \"cd ${DEPLOYMENT_DIR} && ./stop.sh\"\n"
