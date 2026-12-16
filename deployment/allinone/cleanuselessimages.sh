#!/bin/bash

# 清理无用 Docker 镜像
#
# 反复 ./build.sh 会留下大量 <none> 悬空镜像（旧版本被新标签顶掉后残留），
# 单个近 1GB，堆积后吃满磁盘。这里一条命令清掉。
#
# 默认只清理悬空镜像（安全，不动任何带标签的镜像）；
# -a 额外清理「没有任何容器在用」的本部署旧版本镜像（只限 doc-view-allinone）；
# -b 额外清理构建缓存（build cache 通常比镜像本身还大）；
# 无论哪种模式，都不会动「正在被容器使用」的镜像。
#
# 用法:
#   ./cleanuselessimages.sh              # 只清悬空镜像（推荐）
#   ./cleanuselessimages.sh -a           # 连未被容器使用的旧版本镜像一起清
#   ./cleanuselessimages.sh -a -b        # 额外清构建缓存
#   ./cleanuselessimages.sh -y           # 跳过确认，直接干
#   ./cleanuselessimages.sh -h           # 帮助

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

CLEAN_ALL=0      # 是否清理未被容器使用的带标签镜像
CLEAN_BUILD=0    # 是否清理构建缓存
SKIP_CONFIRM=0   # 是否跳过确认
FORCE=0          # 是否连当前部署镜像（未被容器引用时）一起清
DRY_RUN=0        # 是否只预览不删除

show_help() {
    echo "用法: $0 [选项]"
    echo ""
    echo "选项:"
    echo "  -a, --all        额外清理本部署（doc-view-allinone）未被容器使用的旧版本镜像"
    echo "  -b, --builder    额外清理构建缓存（docker builder prune）"
    echo "  -f, --force      连当前部署镜像（doc-view-allinone）也一起清理"
    echo "  -y, --yes        跳过确认直接执行"
    echo "  -n, --dry-run    只打印将要清理的内容，不实际删除"
    echo "  -h, --help       显示帮助信息"
    echo ""
    echo "说明: 正在被任何容器（运行中或已停止）使用的镜像不会被删除。"
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -a|--all)      CLEAN_ALL=1; shift ;;
        -b|--builder)  CLEAN_BUILD=1; shift ;;
        -f|--force)    FORCE=1; shift ;;
        -y|--yes)      SKIP_CONFIRM=1; shift ;;
        -n|--dry-run)  DRY_RUN=1; SKIP_CONFIRM=1; shift ;;
        -h|--help)     show_help; exit 0 ;;
        *) echo -e "${RED}错误: 未知参数 '$1'${NC}"; show_help; exit 1 ;;
    esac
done

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  Doc View AllInOne 无用镜像清理${NC}"
echo -e "${BLUE}========================================${NC}\n"

if ! command -v docker &> /dev/null; then
    echo -e "${RED}错误: Docker 未安装${NC}"
    exit 1
fi

if ! docker info &> /dev/null; then
    echo -e "${RED}错误: Docker 守护进程未运行${NC}"
    exit 1
fi

# 当前部署镜像（compose 里声明的），默认保留，避免清完还得重新 build
DEPLOY_IMAGE=""
if [ -f "docker-compose.yml" ]; then
    COMPOSE_IMAGE=$(awk '/^[[:space:]]*image:[[:space:]]*/{print $2; exit}' docker-compose.yml)
    if [ -n "$COMPOSE_IMAGE" ]; then
        export IMAGE_VERSION="${IMAGE_VERSION:-1.0.0}"
        export PLATFORM_TAG="${PLATFORM_TAG:-}"
        if [ -z "$PLATFORM_TAG" ]; then
            case "$(uname -m)" in
                x86_64) PLATFORM_TAG="amd64" ;;
                *)      PLATFORM_TAG="arm64" ;;
            esac
        fi
        eval "DEPLOY_IMAGE=\"${COMPOSE_IMAGE}\"" 2>/dev/null || DEPLOY_IMAGE="$COMPOSE_IMAGE"
    fi
fi

# 部署镜像仓库名（doc-view-allinone）：-a 模式只在这些镜像里挑旧的清
DEPLOY_REPO=""
if [ -n "$DEPLOY_IMAGE" ]; then
    DEPLOY_REPO="${DEPLOY_IMAGE%%:*}"
fi

# 所有容器（运行中 + 已停止）引用过的镜像 ID（短格式，与 docker images 的 ID 对齐）
USED_IDS=""
if [ -n "$(docker ps -aq)" ]; then
    USED_IDS=$(docker ps -aq | xargs docker inspect --format '{{.Image}}' 2>/dev/null \
        | sed 's/^sha256://' | cut -c1-12 | sort -u)
fi

is_used() {
    echo "$USED_IDS" | grep -qx "$1"
}

# 当前部署镜像的 ID（存在时才需要保留）
DEPLOY_IMAGE_ID=""
if [ -n "$DEPLOY_IMAGE" ]; then
    DEPLOY_IMAGE_ID=$(docker image inspect --format '{{.Id}}' "$DEPLOY_IMAGE" 2>/dev/null \
        | sed 's/^sha256://' | cut -c1-12)
fi

# 悬空镜像（<none>）：旧构建被新标签顶掉后的残留
DANGLING_IDS=$(docker images --format '{{.ID}} {{.Repository}}' | awk '$2 == "<none>" {print $1}' | sort -u)

# 未被容器使用的本部署旧版本镜像（只限 doc-view-allinone，不碰其它项目的镜像）
UNUSED_IDS=""
if [ "$CLEAN_ALL" -eq 1 ] && [ -n "$DEPLOY_REPO" ]; then
    UNUSED_IDS=$(docker images --format '{{.ID}} {{.Repository}}' | awk -v repo="$DEPLOY_REPO" '$2 == repo {print $1}' | sort -u | while read -r id; do
        [ -z "$id" ] && continue
        is_used "$id" && continue
        # 当前部署镜像默认保留，除非 --force
        if [ "$FORCE" -eq 0 ] && [ "$id" = "$DEPLOY_IMAGE_ID" ] && [ -n "$DEPLOY_IMAGE_ID" ]; then
            continue
        fi
        echo "$id"
    done)
fi

# 汇总待删清单
TARGET_IDS=$(printf "%s\n%s" "$DANGLING_IDS" "$UNUSED_IDS" | grep -v '^$' | sort -u)

# 打印镜像清单
echo -e "${YELLOW}当前镜像:${NC}"
docker images

echo -e "\n${YELLOW}待清理的镜像:${NC}"
if [ -z "$TARGET_IDS" ]; then
    echo -e "  ${GREEN}无悬空镜像，也没有多余镜像${NC}"
else
    # 按 ID 匹配出完整清单（仓库:标签 + 大小）
    echo "$TARGET_IDS" | while read -r id; do
        [ -z "$id" ] && continue
        docker images --format '{{.ID}}|{{.Repository}}:{{.Tag}}|{{.Size}}' \
            | grep "^${id}|" | while IFS='|' read -r iid repo size; do
                echo -e "  ${CYAN}${iid}${NC}  ${repo}  ${size}"
            done
    done
fi

if [ "$CLEAN_BUILD" -eq 1 ]; then
    echo -e "\n${YELLOW}构建缓存:${NC}"
    docker builder du 2>/dev/null | tail -n 5 || echo "  (无缓存信息)"
fi

# 确认
if [ "$SKIP_CONFIRM" -eq 0 ]; then
    if [ -z "$TARGET_IDS" ] && [ "$CLEAN_BUILD" -eq 0 ]; then
        echo -e "\n${GREEN}没有需要清理的内容${NC}\n"
        exit 0
    fi
    echo ""
    read -r -p "确认清理？(y/N) " REPLY
    if [[ ! "$REPLY" =~ ^[Yy]$ ]]; then
        echo -e "${YELLOW}已取消${NC}"
        exit 0
    fi
fi

echo ""
# 删除镜像
if [ "$DRY_RUN" -eq 1 ]; then
    echo -e "${YELLOW}[dry-run] 不会实际删除任何镜像${NC}"
    echo -e "\n${BLUE}========================================${NC}"
    echo -e "${BLUE}  dry-run 结束（未做任何改动）${NC}"
    echo -e "${BLUE}========================================${NC}\n"
    exit 0
fi

if [ -n "$TARGET_IDS" ]; then
    echo -e "${YELLOW}清理无用镜像...${NC}"
    echo "$TARGET_IDS" | while read -r id; do
        [ -z "$id" ] && continue
        if docker rmi "$id" > /dev/null 2>&1; then
            echo -e "  ${GREEN}✓${NC} 已删除 $id"
        else
            echo -e "  ${YELLOW}✗${NC} 删除失败 $id（可能正被容器使用）"
        fi
    done
fi

# 清理构建缓存
if [ "$CLEAN_BUILD" -eq 1 ]; then
    echo -e "\n${YELLOW}清理构建缓存...${NC}"
    docker builder prune -f
fi

# 清理结束的悬空镜像（可能被 buildx 缓存引用）
docker image prune -f > /dev/null 2>&1

echo -e "\n${YELLOW}清理后磁盘占用:${NC}"
docker system df

echo -e "\n${GREEN}========================================${NC}"
echo -e "${GREEN}  清理完成${NC}"
echo -e "${GREEN}========================================${NC}\n"
