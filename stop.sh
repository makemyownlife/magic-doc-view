#!/usr/bin/env bash
# 停止 magic-doc-view 本地开发服务（gateway）
#
# 用法:
#   ./stop.sh              # 停止 gateway
#
# 停止策略：按端口找到进程，先 SIGTERM，1s 后仍存活则 SIGKILL
# 对应 ./restart.sh stop，区别是本脚本不会启动任何服务、也不跟踪日志
# 结构参考 douyin-assistant/stop.sh
set -um

ROOT="$(cd "$(dirname "$0")" && pwd)"
GATEWAY_PORT=8094

log() { echo "[stop] $*"; }

usage() {
  echo "用法:"
  echo "  ./stop.sh                 # 停止 gateway"
}

# 按端口停止服务：先 SIGTERM，1s 后仍存活则 SIGKILL
stop_by_port() {
  local name="$1" port="$2" pids
  pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u)"
  if [ -n "$pids" ]; then
    log "停止 $name (端口 $port, PID: $(echo "$pids" | tr '\n' ' '))"
    kill $pids 2>/dev/null
    sleep 1
    pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u)"
    [ -n "$pids" ] && kill -9 $pids 2>/dev/null
  else
    log "$name 未在运行 (端口 $port)"
  fi
}

stop_service() {
  stop_by_port "gateway" "$GATEWAY_PORT"
  # 兜底清理 gateway 二进制进程（cargo run 父进程会随子进程退出）
  pkill -f "target/debug/doc-view-gateway" 2>/dev/null
}

TARGET="${1:-all}"
case "$TARGET" in
  -h|--help|help)
    usage; exit 0 ;;
  all|gateway) ;;
  *)
    echo "未知目标: $TARGET"; usage; exit 1 ;;
esac

stop_service
log "已停止 ($TARGET)"
